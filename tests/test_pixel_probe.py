"""Probe: can a single window pixel be read directly (no full-frame grab)?

Compares cost + validity of five sampling paths against the game window:
  A  GetWindowDC + GetPixel      (zero-copy GDI read; expected to FAIL on UE5)
  B  GetDC + GetPixel           (client DC; expected to FAIL on UE5)
  C  PrintWindow + DIB + pixel  (current ps1 / Whimbox path, whole window)
  D  PrintWindow into a 1x1 bmp + GetPixel
  E  desktop DC + GetPixel at the window's screen coordinate

Read-only: never sends input, never changes foreground.
Run: python tests/test_pixel_probe.py [--rounds 20]
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from ctypes import wintypes

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_pw_color_probe import Ps1Replica, _user32, _gdi32

from whimbox.common.handle_lib import HANDLE_OBJ

GetWindowDC = _user32.GetWindowDC
GetDC = _user32.GetDC
ReleaseDC = _user32.ReleaseDC
GetPixel = _gdi32.GetPixel
GetClientRect = _user32.GetClientRect

GetWindowDC.argtypes = [wintypes.HWND]
GetWindowDC.restype = wintypes.HDC
GetDC.argtypes = [wintypes.HWND]
GetDC.restype = wintypes.HDC
ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
GetPixel.restype = wintypes.DWORD
GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ


def split_colorref(v: int) -> tuple[int, int, int] | None:
    if v == 0xFFFFFFFF:
        return None
    return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)  # COLORREF = 0x00BBGGRR -> RGB


class Probe:
    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.ps1 = Ps1Replica(hwnd)
        wr = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(wr))
        cr = wintypes.RECT()
        GetClientRect(hwnd, ctypes.byref(cr))
        self.border_x = (wr.right - wr.left - cr.right) // 2
        self.border_y = wr.bottom - wr.top - cr.bottom - self.border_x
        self.px = (wr.right - wr.left) // 2       # window coords
        self.py = (wr.bottom - wr.top) // 2
        self.cx = self.px - self.border_x         # client coords
        self.cy = self.py - self.border_y
        self.sx = wr.left + self.px               # screen coords
        self.sy = wr.top + self.py
        self._one_bmp = _gdi32.CreateCompatibleBitmap(GetWindowDC(hwnd), 1, 1)
        self._one_dc = _gdi32.CreateCompatibleDC(None)
        self._old = _gdi32.SelectObject(self._one_dc, self._one_bmp)

    def a_getwindowdc(self):
        hdc = GetWindowDC(self.hwnd)
        try:
            return split_colorref(GetPixel(hdc, self.px, self.py))
        finally:
            ReleaseDC(self.hwnd, hdc)

    def b_getdc(self):
        hdc = GetDC(self.hwnd)
        try:
            return split_colorref(GetPixel(hdc, self.cx, self.cy))
        finally:
            ReleaseDC(self.hwnd, hdc)

    def c_printwindow_dib(self):
        if not self.ps1.grab():
            return None
        return self.ps1.pixel(self.px, self.py)

    def d_printwindow_1x1(self):
        if not _user32.PrintWindow(self.hwnd, self._one_dc, 2):
            return None
        return split_colorref(GetPixel(self._one_dc, 0, 0))

    def e_desktop_dc(self):
        hdc = GetDC(0)
        try:
            return split_colorref(GetPixel(hdc, self.sx, self.sy))
        finally:
            ReleaseDC(0, hdc)


def measure(fn, rounds: int):
    colors = []
    t0 = time.perf_counter()
    for _ in range(rounds):
        colors.append(fn())
    dt = time.perf_counter() - t0
    valid = [c for c in colors if c is not None]
    uniq = {}
    for c in colors:
        uniq[c] = uniq.get(c, 0) + 1
    return {
        "ms_per_call": round(dt * 1000.0 / rounds, 2),
        "valid_rate": round(100.0 * len(valid) / rounds, 1),
        "unique": len(uniq),
        "top": sorted(uniq.items(), key=lambda kv: -kv[1])[:3],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=20)
    args = ap.parse_args()

    print("[1] binding ...")
    HANDLE_OBJ.auto_bind()
    hwnd = HANDLE_OBJ.get_handle()
    if not hwnd:
        print("    no game window")
        return 2
    p = Probe(hwnd)
    print(f"    hwnd={hwnd} pid={HANDLE_OBJ.pid}")
    print(f"    sample points: window=({p.px},{p.py}) client=({p.cx},{p.cy}) screen=({p.sx},{p.sy})")

    methods = [
        ("A GetWindowDC+GetPixel", p.a_getwindowdc),
        ("B GetDC+GetPixel", p.b_getdc),
        ("C PrintWindow+DIB", p.c_printwindow_dib),
        ("D PrintWindow->1x1", p.d_printwindow_1x1),
        ("E desktop DC+GetPixel", p.e_desktop_dc),
    ]
    # Reference: path C is the only window-level path known to render UE5 content.
    ref = [p.c_printwindow_dib() for _ in range(args.rounds)]
    ref = [c for c in ref if c is not None]
    ref_mean = tuple(round(sum(c[i] for c in ref) / len(ref)) for i in range(3)) if ref else (0, 0, 0)

    print(f"\n[2] {args.rounds} calls per method (single-threaded); ref C mean={ref_mean}:")
    verdicts = []
    for name, fn in methods:
        r = measure(fn, args.rounds)
        avg = tuple(round(sum(c[i] for c, _ in r["top"]) / max(1, len(r["top"]))) for i in range(3))
        delta = round(sum(abs(a - b) for a, b in zip(avg, ref_mean)) / 3, 1)
        # A static game frame legitimately yields one color, so uniqueness is
        # not a validity criterion; agreement with the known-good path C is.
        usable = r["valid_rate"] >= 99.0 and delta < 40
        verdicts.append((name, usable))
        top = ", ".join(f"{c}x{n}" for c, n in r["top"])
        print(f"    {name:26s} {r['ms_per_call']:7.2f} ms  valid={r['valid_rate']:5.1f}%  "
              f"uniq={r['unique']:2d}  delta={delta:6.1f}  top=[{top}]")

    print("\n[3] VERDICT")
    for name, usable in verdicts:
        print(f"    {name:26s} {'USABLE' if usable else 'NOT usable for UE5 transition detection'}")


if __name__ == "__main__":
    main()
