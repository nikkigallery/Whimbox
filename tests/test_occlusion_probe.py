"""Occlusion test: can sample points still read game pixels when the game
window is COVERED by another window (the real 'background' condition)?

Creates a small topmost solid-color window over the sample point, then
re-measures every sampling path. A path is truly background-capable only if
its color is UNCHANGED by the occlusion.

Paths:
  A GetWindowDC+GetPixel / B GetDC+GetPixel  (GDI direct, zero-copy)
  C PrintWindow+DIB                          (window-level render, current path)
  E desktop DC+GetPixel                      (screen coordinate read)

Read-only w.r.t. the game: never sends input, never changes game foreground.
Run: python tests/test_occlusion_probe.py --rounds 12
"""
from __future__ import annotations

import argparse
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import win32api
import win32con
import win32gui
from PIL import ImageGrab

from test_pixel_probe import Probe
from whimbox.common.handle_lib import HANDLE_OBJ

OCC_CLASS = "WhimboxOcclusionProbe"
OCC_RGB = (0, 255, 0)  # pure green so it is unmistakable


def make_occluder(x: int, y: int, w: int = 180, h: int = 180):
    sw = win32api.GetSystemMetrics(win32con.SM_CXSCREEN)
    sh = win32api.GetSystemMetrics(win32con.SM_CYSCREEN)
    x = max(w // 2 + 1, min(sw - w // 2 - 1, x))
    y = max(h // 2 + 1, min(sh - h // 2 - 1, y))

    wc = win32gui.WNDCLASS()
    wc.style = win32con.CS_HREDRAW | win32con.CS_VREDRAW
    wc.lpfnWndProc = win32gui.DefWindowProc
    wc.hInstance = win32api.GetModuleHandle(None)
    wc.hIcon = 0
    wc.hCursor = 0
    wc.hbrBackground = win32gui.CreateSolidBrush(win32api.RGB(*OCC_RGB))
    wc.lpszClassName = OCC_CLASS
    try:
        win32gui.RegisterClass(wc)
    except win32gui.error:
        pass  # class already registered
    hwnd = win32gui.CreateWindowEx(
        win32con.WS_EX_TOPMOST | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW,
        OCC_CLASS, "Occluder", win32con.WS_POPUP | win32con.WS_VISIBLE,
        x - w // 2, y - h // 2, w, h, 0, 0, wc.hInstance, None,
    )
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, x - w // 2, y - h // 2, w, h,
                          win32con.SWP_SHOWWINDOW | win32con.SWP_NOACTIVATE)
    win32gui.UpdateWindow(hwnd)

    # No message loop in this console script -> WM_PAINT is never dispatched.
    # Paint synchronously into the window DC so the occluder is really green.
    hdc = win32gui.GetWindowDC(hwnd)
    brush = win32gui.CreateSolidBrush(win32api.RGB(*OCC_RGB))
    win32gui.FillRect(hdc, (0, 0, w, h), brush)
    win32gui.DeleteObject(brush)
    win32gui.ReleaseDC(hwnd, hdc)
    for _ in range(5):
        win32gui.PumpWaitingMessages()
    return hwnd


def sample_all(p: Probe, rounds: int):
    names = [
        ("A GetWindowDC+GetPixel", p.a_getwindowdc),
        ("B GetDC+GetPixel", p.b_getdc),
        ("C PrintWindow+DIB", p.c_printwindow_dib),
        ("E desktop DC+GetPixel", p.e_desktop_dc),
    ]
    out = {}
    for name, fn in names:
        colors = [fn() for _ in range(rounds)]
        valid = [c for c in colors if c]
        if not valid:
            out[name] = (None, 0.0)
            continue
        avg = tuple(round(sum(c[i] for c in valid) / len(valid)) for i in range(3))
        out[name] = (avg, 100.0 * len(valid) / rounds)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=12)
    args = ap.parse_args()

    print("[1] binding ...")
    HANDLE_OBJ.auto_bind()
    hwnd = HANDLE_OBJ.get_handle()
    if not hwnd:
        print("    no game window")
        return 2
    p = Probe(hwnd)
    print(f"    hwnd={hwnd} pid={HANDLE_OBJ.pid}")
    print(f"    sample: window=({p.px},{p.py}) client=({p.cx},{p.cy}) screen=({p.sx},{p.sy})")

    print("\n[2] BASELINE (game window uncovered):")
    before = sample_all(p, args.rounds)
    for name, (avg, valid) in before.items():
        print(f"    {name:26s} avg={str(avg):16s} valid={valid:.0f}%")

    print(f"\n[3] creating TOPMOST occluder {OCC_RGB} at screen ({p.sx},{p.sy}) ...")
    occ = make_occluder(p.sx, p.sy)
    time.sleep(0.6)
    fg = win32gui.GetForegroundWindow()

    # Ground truth: read the SCREEN pixel with PIL at the sample point. If the
    # occluder really covers it, this must be close to OCC_RGB.
    screen_px = ImageGrab.grab().convert("RGB").getpixel((p.sx, p.sy))
    covered = sum(abs(a - b) for a, b in zip(screen_px, OCC_RGB)) / 3 < 40
    print(f"    occluder hwnd={occ}, foreground={fg}, fg_is_game={fg == hwnd}")
    print(f"    screen pixel at sample point = {screen_px}; occluder really covers it = {covered}")

    try:
        print("\n[4] OCCLUDED (game covered by topmost window):")
        after = sample_all(p, args.rounds)
        for name, (avg, valid) in after.items():
            print(f"    {name:26s} avg={str(avg):16s} valid={valid:.0f}%")

        print("\n[5] VERDICT (window-level path must NOT turn into occluder color):")
        for name in before:
            a = after[name][0]
            if a is None:
                print(f"    {name:26s} INVALID (no color)")
                continue
            if not covered:
                print(f"    {name:26s} INCONCLUSIVE (occluder not covering sample point)")
                continue
            # If the occluded sample equals the occluder color, this path reads
            # the screen composite -> vulnerable to occlusion. Otherwise it is
            # rendering from the target window itself -> background-capable.
            d_occ = sum(abs(x - y) for x, y in zip(a, OCC_RGB)) / 3
            survives = d_occ >= 40
            print(f"    {name:26s} {'SURVIVES occlusion' if survives else 'BLOCKED by occlusion'} "
                  f"(dist_to_occluder={d_occ:.1f})")
    finally:
        win32gui.DestroyWindow(occ)
        print("\n[6] occluder destroyed.")


if __name__ == "__main__":
    main()
