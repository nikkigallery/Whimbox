"""Benchmark: real pwcolor_daemon.ps1 (PowerShell) vs Python PrintWindow+DIB.

Starts the actual ps1 daemon for N seconds, reads its published state-window
title every 0.5s (field 11=fps, 12=avg frame ms), then measures the Python
path for the same duration with the same sample point.

Read-only w.r.t. the game: no input, no foreground change.
Run: python tests/test_ps1_perf.py --seconds 12
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for p in (_ROOT, _HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import win32gui

from test_pixel_probe import Probe
from whimbox.common.handle_lib import HANDLE_OBJ

PS1 = r"C:\Users\Public\pwcolor_daemon.ps1"
STOP_FILE = r"C:\Users\Public\pwcolor_stop.txt"
STATE_CLASS = "PwStateWindow"


def read_state():
    hwnd = win32gui.FindWindow(STATE_CLASS, None)
    if not hwnd:
        return None
    title = win32gui.GetWindowText(hwnd)
    parts = title.split("|")
    if len(parts) < 13:
        return None
    return {
        "status": parts[1], "state": parts[2], "color": parts[3],
        "frames": parts[9], "fails": parts[10], "fps": parts[11],
        "avg_ms": parts[12], "size": parts[15] if len(parts) > 15 else "?",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=12)
    args = ap.parse_args()

    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)

    print(f"[1] starting real ps1 daemon for {args.seconds}s ...")
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", PS1, "-RunSeconds", str(args.seconds), "-Hz", "20"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)

    t0 = time.monotonic()
    while time.monotonic() - t0 < 6:
        if read_state():
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)

    last = None
    while time.monotonic() - t0 < args.seconds + 2:
        s = read_state()
        if s:
            last = s
            if s["status"] != "RUNNING":
                break
        if proc.poll() is not None and not s:
            break
        time.sleep(0.5)

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    err = proc.stderr.read().strip()
    if err:
        print("    ps1 stderr:", err[:400])

    print("[2] PowerShell result:")
    if last:
        print(f"    status={last['status']} size={last['size']} "
              f"fps={last['fps']} avg_frame_ms={last['avg_ms']} frames={last['frames']} fails={last['fails']}")
    else:
        print("    !! no state window observed (ps1 failed to start?)")

    print(f"\n[3] Python PrintWindow+DIB for {args.seconds}s (same window, same point) ...")
    HANDLE_OBJ.auto_bind()
    hwnd = HANDLE_OBJ.get_handle()
    if not hwnd:
        print("    no game window")
        return 2
    p = Probe(hwnd)
    n = 0
    t1 = time.perf_counter()
    while time.perf_counter() - t1 < args.seconds:
        p.c_printwindow_dib()
        n += 1
    dt = time.perf_counter() - t1
    print(f"    fps={n / dt:.2f}  ms_per_call={dt * 1000 / n:.2f}  frames={n}")

    if last and last["fps"] not in ("", "0"):
        try:
            pf = float(last["fps"])
            print(f"\n[4] RATIO: PowerShell {pf:.1f} fps  vs  Python {n / dt:.1f} fps "
                  f"-> PowerShell is {pf / (n / dt):.2f}x {'FASTER' if pf > n / dt else 'SLOWER'}")
        except ValueError:
            pass


if __name__ == "__main__":
    main()
