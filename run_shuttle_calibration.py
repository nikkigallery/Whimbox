"""Run a real 5-10 round shuttle-adventure calibration immediately.

This is the "I'll do it myself" calibration entry: it binds to the live game
window, plays real mini-game rounds, and writes both the timeline log and the
cached average to logs/.  Run with the App's embedded Python.
"""
from __future__ import annotations

import time

from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.task.minigame_task import shuttle_adventure_task as mod

# Live game window discovered by enumerating UnrealWindow windows.
GAME_PID = 47652
GAME_HWND = 4396980
ROUNDS = 8


def main() -> None:
    # Bind in place: HANDLE_OBJ is a module-level singleton, never replace it.
    HANDLE_OBJ.pid = GAME_PID
    HANDLE_OBJ._native_handle = GAME_HWND
    print(f"bound: hwnd={HANDLE_OBJ.get_handle()} pid={HANDLE_OBJ.pid}", flush=True)

    # No RPC event loop in a standalone process; keep logs on stdout instead of
    # blocking on the GUI queue.
    def log_to_gui(self, message, *args, **kwargs):  # noqa: ANN001
        print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)

    mod.ShuttleAdventureTask.log_to_gui = log_to_gui

    task = mod.ShuttleAdventureTask(
        session_id="manual_calibration",
        calibration_only=True,
        calibration_rounds=ROUNDS,
        max_rounds=ROUNDS,
    )
    print(f"calibration started: {ROUNDS} rounds", flush=True)
    task.task_run()
    progress = task.get_progress()
    print(f"FINISHED: rounds={progress['round']} avg={progress['avg_sec_per_round']}s", flush=True)


if __name__ == "__main__":
    main()
