"""Optimal-mode auto-loop tester: console panel + pynput global hotkeys.

F8 starts the WHOLE loop (not a single F press):
  SEEK_F       every 100ms send F (background) until the screen goes pure black
  WAIT_BLACK_END  wait until the color returns (0,0,0 -> non-black)
  OPTIMAL      run one fixed W/D sequence (the Q script's Optimal mode)
  WAIT_NEXT_BLACK  wait for the next transition black (mini-game ends by itself)
  -> on black exit, start the next round (back to SEEK_F)

F9 pauses / resumes. F10 stops the script and saves the timeline.

All key sends use PostMessage with scan codes (true background, no foreground
steal). Sampling uses PrintWindow + DIB (works under occlusion). Transition
black is strict (0,0,0) per user; a 2-frame confirmation avoids flicker.

Run: python tests/optimal_hotkey_tester.py [--delay-scale 1.0] [--hz 20]
Smoke: python tests/optimal_hotkey_tester.py --auto-start --dry-run --seconds 2
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for p in (_ROOT, _HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import win32con
import win32gui
from pynput import keyboard

from test_pixel_probe import Probe
from whimbox.common.handle_lib import HANDLE_OBJ

OUT_DIR = os.path.join(_HERE, "optimal_out")

KEY = {"F": (0x46, 0x21), "W": (0x57, 0x11), "D": (0x44, 0x20)}

OPTIMAL_STEPS = [
    ("delay_start", 3000), ("W_down", 0), ("delay_350", 350),
    ("D_down", 0), ("delay_800", 800), ("D_up", 0),
    ("delay_5100", 5100), ("D_down", 0), ("delay_1700", 1700),
    ("D_up", 0), ("delay_2500", 2500), ("W_up", 0),
]

PHASE_IDLE = "IDLE"
PHASE_SEEK = "SEEK_F"
PHASE_WAIT_END = "WAIT_BLACK_END"
PHASE_OPTIMAL = "OPTIMAL"
PHASE_WAIT_NEXT = "WAIT_NEXT_BLACK"


def transition_black(color) -> bool:
    return color is not None and color[0] == 0 and color[1] == 0 and color[2] == 0


class Tester:
    def __init__(self, hwnd, pid, probe, hz, scale, hold, seek_interval,
                 confirm, dry_run):
        self.hwnd, self.pid, self.probe = hwnd, pid, probe
        self.period = 1.0 / hz
        self.scale, self.hold = scale, hold
        self.seek_interval = seek_interval
        self.confirm = max(1, confirm)
        self.dry_run = dry_run
        self.t0 = time.monotonic()
        self.running = True
        self.started = False
        self.paused = False
        self.phase = PHASE_IDLE
        self.after_black = PHASE_OPTIMAL
        self.round = 0
        self._seek_presses = 0
        self.black_now = False
        self._raw_black = False
        self._streak = 0
        self.log_enabled = True
        self.timeline = []
        self.lock = threading.Lock()
        self.cmds = queue.Queue()
        self.frames = 0
        self.last_color = None

    # ---------- logging ----------
    def log(self, event, color=None, extra=""):
        t = time.monotonic() - self.t0
        with self.lock:
            self.timeline.append({
                "t": round(t, 3), "event": event,
                "color": list(color) if color else None,
                "state": "BLACK" if self.black_now else "COLOR",
                "phase": self.phase, "round": self.round, "extra": extra,
            })
        cs = str(color) if color else "-"
        print(f"[{t:7.2f}s] r{self.round} {self.phase:15s} {event:16s} "
              f"{extra:22s} color={cs}")

    # ---------- input ----------
    def _send(self, name, down=None, hold=None):
        vk, scan = KEY[name]
        if down is None:  # tap
            lparams = [(scan << 16) | 0x00000001, (scan << 16) | 0xC0000001]
        elif down:
            lparams = [(scan << 16) | 0x00000001]
        else:
            lparams = [(scan << 16) | 0xC0000001]
        if self.dry_run:
            return
        for i, lp in enumerate(lparams):
            msg = win32con.WM_KEYDOWN if (down is True or (down is None and i == 0)) else win32con.WM_KEYUP
            win32gui.PostMessage(self.hwnd, msg, vk, lp)
            if down is None and i == 0:
                time.sleep(hold if hold is not None else self.hold)

    # ---------- sampler ----------
    def sample_loop(self):
        next_tick = time.monotonic()
        while self.running:
            color = self.probe.c_printwindow_dib()
            if color is not None:
                self.last_color = color
                candidate = transition_black(color)
                if candidate == self._raw_black:
                    self._streak += 1
                else:
                    self._raw_black = candidate
                    self._streak = 1
                if self._streak >= self.confirm:
                    confirmed = self._raw_black
                    if confirmed != self.black_now:
                        self.black_now = confirmed
                        if self.log_enabled:
                            self.log("PIXEL_BLACK" if confirmed else "PIXEL_COLOR", color)
            self.frames += 1
            next_tick += self.period
            sleep = next_tick - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_tick = time.monotonic()

    # ---------- state machine ----------
    def wait_black(self, want, timeout):
        deadline = time.monotonic() + timeout if timeout > 0 else None
        while self.running and not self.paused:
            if self.black_now == want:
                return True
            if deadline and time.monotonic() > deadline:
                return False
            time.sleep(0.01)
        return False

    def run_optimal(self):
        self.log("OPTIMAL_START", self.last_color)
        for label, delay_ms in OPTIMAL_STEPS:
            if not self.running or self.paused:
                return
            if delay_ms:
                time.sleep(delay_ms / 1000.0 * self.scale)
            if label.endswith("_down") or label.endswith("_up"):
                name = label.split("_")[0]
                down = label.endswith("_down")
                self._send(name, down=down)
                self.log(label, self.last_color)
        self.log("OPTIMAL_END", self.last_color)

    def worker_loop(self):
        while self.running:
            if self.paused or not self.started:
                time.sleep(0.03)
                continue
            phase = self.phase
            if phase == PHASE_SEEK:
                if self.black_now:
                    self.log("BLACK_ENTER", self.last_color,
                             f"F_presses={self._seek_presses}")
                    self.after_black = PHASE_OPTIMAL
                    self.phase = PHASE_WAIT_END
                else:
                    # Do not log every F (would flood timeline on long runs);
                    # only count them and report at the transition.
                    self._seek_presses += 1
                    self._send("F", hold=min(self.hold, 0.05))
                    time.sleep(max(0.0, self.seek_interval - min(self.hold, 0.05)))
            elif phase == PHASE_WAIT_END:
                if not self.black_now:
                    self.log("BLACK_EXIT", self.last_color, "color returned")
                    self.phase = self.after_black
                    if self.phase == PHASE_SEEK:
                        self.round += 1
                        self.log("NEXT_ROUND", self.last_color, f"round={self.round}")
                else:
                    time.sleep(0.02)
            elif phase == PHASE_OPTIMAL:
                self.run_optimal()
                self.phase = PHASE_WAIT_NEXT
                self.log("WAIT_NEXT_BLACK", self.last_color)
            elif phase == PHASE_WAIT_NEXT:
                if self.black_now:
                    self.log("NEXT_BLACK_ENTER", self.last_color, "mini-game ended")
                    self.after_black = PHASE_SEEK
                    self.phase = PHASE_WAIT_END
                else:
                    time.sleep(0.02)
            else:
                time.sleep(0.05)

    # ---------- commands ----------
    def command_loop(self):
        while self.running:
            try:
                cmd = self.cmds.get(timeout=0.1)
            except queue.Empty:
                continue
            if cmd == "start":
                if not self.started:
                    self.started = True
                    self.phase = PHASE_SEEK
                    self.log("START", self.last_color, "loop armed")
                else:
                    print("    [already running]")
            elif cmd == "pause":
                self.paused = not self.paused
                self.log_enabled = not self.paused
                self.log("PAUSE" if self.paused else "RESUME", self.last_color)
                if not self.paused:
                    self.black_now = transition_black(self.last_color)
                    self._raw_black = self.black_now
                    self._streak = self.confirm
            elif cmd == "stop":
                self.log("STOP", self.last_color)
                self.running = False
                break

    def save(self):
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, "timeline.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "pid": self.pid, "hwnd": self.hwnd, "dry_run": self.dry_run,
                "hz": round(1 / self.period, 1), "seek_interval": self.seek_interval,
                "scale": self.scale, "frames": self.frames,
                "timeline": self.timeline,
            }, fh, indent=2, ensure_ascii=False)
        return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--delay-scale", type=float, default=1.0)
    ap.add_argument("--hold", type=float, default=0.1)
    ap.add_argument("--seek-interval", type=float, default=0.1, help="F repeat period (s)")
    ap.add_argument("--confirm", type=int, default=2, help="consecutive frames to confirm black")
    ap.add_argument("--seconds", type=float, default=0.0, help="auto-stop after N seconds (0=off)")
    ap.add_argument("--auto-start", action="store_true", help="start immediately (smoke test)")
    ap.add_argument("--dry-run", action="store_true", help="log but do NOT send any keys")
    args = ap.parse_args()

    print("[1] binding game instance ...")
    HANDLE_OBJ.auto_bind()
    hwnd, pid = HANDLE_OBJ.get_handle(), HANDLE_OBJ.pid
    if not hwnd:
        print("    !! no game window; start the game first")
        return 2
    probe = Probe(hwnd)

    t = Tester(hwnd, pid, probe, args.hz, args.delay_scale, args.hold,
               args.seek_interval, args.confirm, args.dry_run)
    print(f"    hwnd={hwnd} pid={pid}, sample=({probe.px},{probe.py})")

    print("\n" + "=" * 64)
    print("  F8 = START auto-loop     F9 = PAUSE / RESUME     F10 = STOP")
    print("  loop: send F every 100ms -> pure black -> color -> Optimal")
    print("        -> wait next black -> color -> next round")
    print(f"  scale={args.delay_scale}  seek={args.seek_interval}s  confirm={args.confirm} frames"
          f"  dry_run={args.dry_run}")
    print("  Set the game to the shuttle-adventure entry BEFORE pressing F8.")
    print("=" * 64 + "\n")

    hotkeys = keyboard.GlobalHotKeys({
        "<f8>": lambda: t.cmds.put("start"),
        "<f9>": lambda: t.cmds.put("pause"),
        "<f10>": lambda: t.cmds.put("stop"),
    })
    hotkeys.start()

    threading.Thread(target=t.sample_loop, daemon=True).start()
    threading.Thread(target=t.worker_loop, daemon=True).start()
    threading.Thread(target=t.command_loop, daemon=True).start()

    if args.auto_start:
        t.cmds.put("start")

    try:
        while t.running:
            time.sleep(0.1)
            if args.seconds and (time.monotonic() - t.t0) >= args.seconds:
                t.running = False
    except KeyboardInterrupt:
        t.running = False
    finally:
        hotkeys.stop()
        time.sleep(0.2)
        path = t.save()
        print(f"\n[2] saved {len(t.timeline)} events to {path}")
        rounds = [r["t"] for r in t.timeline if r["event"] == "NEXT_ROUND"]
        if rounds:
            print(f"    rounds completed at: {[round(x, 2) for x in rounds]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
