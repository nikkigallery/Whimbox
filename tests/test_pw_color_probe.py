"""Read-only probe: Whimbox PrintWindow capture vs pwcolor_daemon.ps1 sampling.

Goal: prove that Python (Whimbox's own capture stack) can produce the same
black/color transition signal that the 按键精灵 helper gets via PowerShell.

This script never sends input, never changes foreground, never moves the cursor.
It only calls PrintWindow on the bound game window and reads pixels.

Usage (use the app's embedded python, it has numpy/PIL/pywin32/cv2):
  python tests/test_pw_color_probe.py --seconds 20
  python tests/test_pw_color_probe.py --seconds 60 --hz 20 --save-images

Output: tests/pw_color_out/  (screenshots + summary.json)
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import numpy as np
from PIL import Image

import win32gui  # noqa: F401  (also ensures pywin32 is importable)

from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.interaction.capture import PrintWindowCapture
from whimbox.platform.factory import get_capture_manager

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pw_color_out")

# ---------------------------------------------------------------------------
# ctypes replica of the exact sampling logic in C:\Users\Public\pwcolor_daemon.ps1
#   GetWindowRect (whole window, incl. titlebar) + PrintWindow(flag=2) + DIB
# ---------------------------------------------------------------------------

class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32
_user32.SetProcessDPIAware()
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user32.PrintWindow.restype = wintypes.BOOL
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ


class Ps1Replica:
    """Byte-for-byte equivalent of PwDaemon in pwcolor_daemon.ps1."""

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect failed")
        self.w = rect.right - rect.left
        self.h = rect.bottom - rect.top
        if self.w < 50 or self.h < 50:
            raise RuntimeError(f"bad window size {self.w}x{self.h}")

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.w
        bmi.bmiHeader.biHeight = -self.h  # top-down, same as ps1
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        self.mem_dc = _gdi32.CreateCompatibleDC(None)
        self.bits = ctypes.c_void_p()
        self.dib = _gdi32.CreateDIBSection(
            self.mem_dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0
        )
        if not self.dib or not self.bits.value:
            raise RuntimeError("CreateDIBSection failed")
        self.old = _gdi32.SelectObject(self.mem_dc, self.dib)
        self._pixels = ctypes.cast(self.bits, ctypes.POINTER(ctypes.c_uint32))

    def grab(self) -> bool:
        return bool(_user32.PrintWindow(self.hwnd, self.mem_dc, 2))

    def pixel(self, x: int, y: int) -> tuple[int, int, int] | None:
        if x < 0 or x >= self.w or y < 0 or y >= self.h:
            return None
        v = self._pixels[y * self.w + x]
        return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)

    def snapshot_rgb(self) -> np.ndarray | None:
        if not self.grab():
            return None
        flat = np.ctypeslib.as_array(self._pixels, shape=(self.w * self.h,))
        img = flat.reshape((self.h, self.w)).astype(np.uint32)
        rgb = np.dstack(((img >> 16) & 0xFF, (img >> 8) & 0xFF, img & 0xFF)).astype(np.uint8)
        return rgb


BLACK_THRESHOLD = 1  # user-verified: transitions are pure (0,0,0); dark costume never is


def is_black(rgb) -> bool:
    """Transition black is exact (0,0,0); a dark costume/hair never renders
    as pure black in practice, so keep the threshold tight to avoid false
    positives. Configurable via BLACK_THRESHOLD if a game ever needs it."""
    if rgb is None:
        return False
    t = BLACK_THRESHOLD
    return int(rgb[0]) <= t and int(rgb[1]) <= t and int(rgb[2]) <= t


def center(rgb: np.ndarray):
    h, w = rgb.shape[:2]
    return tuple(int(v) for v in rgb[h // 2, w // 2, :3])


def sample_grid(rgb: np.ndarray, n: int = 3):
    """Average an n x n grid; avoids false BLACK when the single center pixel
    happens to sit on a dark costume/hair region (observed on this game)."""
    h, w = rgb.shape[:2]
    vals = []
    for iy in range(1, n + 1):
        for ix in range(1, n + 1):
            y = min(h - 1, (iy * h) // (n + 1))
            x = min(w - 1, (ix * w) // (n + 1))
            vals.append(rgb[y, x, :3])
    return tuple(int(v) for v in np.mean(vals, axis=0))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--hwnd", type=int, default=0, help="0 = auto-bind via HANDLE_OBJ")
    ap.add_argument("--save-images", action="store_true")
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)

    if args.hwnd:
        hwnd = args.hwnd
        print(f"[1] using explicit hwnd={hwnd}")
    else:
        print("[1] auto-binding running game instance ...")
        HANDLE_OBJ.auto_bind()
        info = HANDLE_OBJ.get_binding_info()
        hwnd = HANDLE_OBJ.get_handle()
        print("    binding:", info)
        if not hwnd:
            print("    !! no bound window, start the game first")
            return 2

    ps1 = Ps1Replica(hwnd)
    wb = PrintWindowCapture(HANDLE_OBJ)
    mgr = get_capture_manager()

    raw = mgr.capture_window(hwnd, HANDLE_OBJ.pid)
    print(f"[2] geometry: ps1 whole-window={ps1.w}x{ps1.h}, "
          f"whimbox raw capture={None if raw is None else (raw.shape[1], raw.shape[0])}")

    px, py = ps1.w // 2, ps1.h // 2  # ps1 default sample point
    print(f"[3] ps1 sample point (window coords): ({px}, {py})")
    print(f"[4] sampling {args.hz:g} Hz for {args.seconds:g}s ...")
    print("     t(s)  ps1_rgb      wb_rgb       black(p/w)  edges(p/w)  fps(p/w)")

    period = 1.0 / args.hz
    t0 = time.monotonic()
    frames = p_frames = w_frames = 0
    p_edges = w_edges = 0
    p_state = w_state = None
    agree = total = 0
    deltas: list[int] = []
    last_report = -1.0

    while True:
        loop_start = time.monotonic()
        elapsed = loop_start - t0
        if elapsed >= args.seconds:
            break

        t_ps1 = ps1.pixel(px, py) if ps1.grab() else None
        wb_frame = wb.capture(force=True)
        t_wb = None if wb_frame is None else center(wb_frame)

        if t_ps1 is not None:
            p_frames += 1
        if t_wb is not None:
            w_frames += 1
        frames += 1

        pb = is_black(t_ps1)
        wb_black = is_black(t_wb)
        if p_state is None:
            p_state, w_state = pb, wb_black
        if pb and not p_state:
            p_edges += 1
        if wb_black and not w_state:
            w_edges += 1
        p_state, w_state = pb, wb_black

        if t_ps1 is not None and t_wb is not None:
            total += 1
            if pb == wb_black:
                agree += 1
            deltas.extend(abs(int(a) - int(b)) for a, b in zip(t_ps1, t_wb))

        sec = int(elapsed)
        if sec != last_report and sec % 5 == 0:
            last_report = sec
            f = elapsed if elapsed else 1.0
            print(f"    {elapsed:6.1f}  {str(t_ps1):12s}  {str(t_wb):12s}  "
                  f"{int(pb)}/{int(wb_black)}          {p_edges}/{w_edges}        "
                  f"{p_frames/f:4.1f}/{w_frames/f:4.1f}")

        if args.save_images and frames == 1:
            if t_ps1 is not None:
                Image.fromarray(ps1.snapshot_rgb()).save(os.path.join(OUT_DIR, "ps1_whole_window.png"))
            if wb_frame is not None:
                Image.fromarray(wb_frame[..., :3][..., ::-1]).save(os.path.join(OUT_DIR, "whimbox_client.png"))

        sleep = period - (time.monotonic() - loop_start)
        if sleep > 0:
            time.sleep(sleep)

    elapsed = time.monotonic() - t0
    summary = {
        "hwnd": hwnd,
        "pid": HANDLE_OBJ.pid,
        "seconds": round(elapsed, 2),
        "ps1_geometry": [ps1.w, ps1.h],
        "whimbox_raw_shape": None if raw is None else [int(raw.shape[1]), int(raw.shape[0])],
        "frames": frames,
        "ps1_frames": p_frames,
        "whimbox_frames": w_frames,
        "ps1_fps": round(p_frames / elapsed, 2) if elapsed else 0,
        "whimbox_fps": round(w_frames / elapsed, 2) if elapsed else 0,
        "black_agreement_pct": round(100.0 * agree / total, 2) if total else None,
        "mean_abs_channel_delta": round(float(np.mean(deltas)), 2) if deltas else None,
        "ps1_black_edges": p_edges,
        "whimbox_black_edges": w_edges,
    }
    path = os.path.join(OUT_DIR, "summary.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)

    print("\n[5] SUMMARY")
    for k, v in summary.items():
        print(f"    {k}: {v}")
    print(f"    saved: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
