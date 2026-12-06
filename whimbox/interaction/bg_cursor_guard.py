"""Cursor guard for the background shuttle-adventure loop.

The mini-game moves the **global** cursor to the viewport centre every time it
ends a round, even when the game window is in the background.  For a user who
is working in another window this yanks their pointer across the screen once
per round (~28 s).

Measured on 2026-12-02 with a 4 ms ``GetCursorPos`` probe over 13 transitions:

* the landing point is constant at the **client-area centre** (1910,441 for a
  window at 1262,10 1296x839) -- 12 px below the window-rect centre;
* the jump happens exactly at the **end of the black transition**, jittering
  +/-80 ms around it;
* it fires **once** per round and then stops moving the pointer;
* 369-1687 px depending on where the user was, at >300 000 px/s.

Timing a restore at a fixed offset from the transition therefore cannot work:
too early and the game's own ``SetCursorPos`` overwrites it.  This guard
instead watches for the jump itself and undoes it, which lands in 4-5 ms --
well under one frame at 60 Hz, so the jump is never rendered.

A human cannot move 250 px within one 4 ms sample (that is 62 000 px/s) and
the landing point is additionally constrained to the client centre, so false
positives are practically impossible.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from whimbox.common.logger import logger

_user32 = ctypes.windll.user32

_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = wintypes.BOOL
_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetClientRect.restype = wintypes.BOOL
_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = wintypes.BOOL

# A human hand peaks around 10 000 px/s; the game teleport measured >300 000.
MAX_SPEED_PX_PER_SEC = 20000.0
# Absolute displacement that no hand can produce inside one sample, used as a
# fallback when the sampler itself is delayed by the GIL.
MIN_JUMP_PX = 250.0
FALLBACK_JUMP_PX = 1000.0
# The landing point must sit near the client centre to count as a game jump.
HIT_RADIUS_PX = 90
SAMPLE_SEC = 0.004


def client_center(hwnd: int) -> tuple[int, int] | None:
    """Return the client-area centre of ``hwnd`` in screen coordinates."""
    rect = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    origin = wintypes.POINT(0, 0)
    if not _user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    return (
        origin.x + (rect.right - rect.left) // 2,
        origin.y + (rect.bottom - rect.top) // 2,
    )


def looks_like_teleport(
    last: tuple[int, int],
    current: tuple[int, int],
    dt: float,
    center: tuple[int, int],
) -> bool:
    """True when the pointer moved in a way only the game can produce.

    Three conditions must all hold: a meaningful displacement, a landing point
    near the client centre, and either teleport speed or an absolute jump that
    is impossible within the sample window.
    """
    dx, dy = current[0] - last[0], current[1] - last[1]
    distance = (dx * dx + dy * dy) ** 0.5
    if distance <= MIN_JUMP_PX:
        return False
    cx, cy = center
    if abs(current[0] - cx) > HIT_RADIUS_PX or abs(current[1] - cy) > HIT_RADIUS_PX:
        return False
    dt = max(0.001, dt)
    if distance / dt > MAX_SPEED_PX_PER_SEC:
        return True
    # Fallback for a sampler delayed by the GIL: 1000 px within 30 ms is still
    # 33 000 px/s, beyond any human hand.
    return distance > FALLBACK_JUMP_PX and dt < 0.03


class CursorGuard(threading.Thread):
    """Undo the mini-game's cursor teleport within a few milliseconds."""

    def __init__(self, hwnd: int, on_restore=None):
        super().__init__(daemon=True, name="bg-cursor-guard")
        self.hwnd = int(hwnd)
        self._on_restore = on_restore
        self._stop = threading.Event()
        self.restores = 0
        self._last_log_at = 0.0
        center = client_center(self.hwnd)
        if center is None:
            raise RuntimeError("cannot resolve client-area centre for cursor guard")
        self.center = center

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        pt = wintypes.POINT()
        last: tuple[int, int] | None = None
        last_at = time.monotonic()
        while not self._stop.is_set():
            _user32.GetCursorPos(ctypes.byref(pt))
            now = time.monotonic()
            current = (int(pt.x), int(pt.y))
            if last is not None and looks_like_teleport(last, current, now - last_at, self.center):
                _user32.SetCursorPos(last[0], last[1])
                self.restores += 1
                self._report(last, current)
                # Keep ``last`` as the user's real position: that is what we
                # restore to if the game jumps again.
                time.sleep(SAMPLE_SEC)
                continue
            last, last_at = current, now
            time.sleep(SAMPLE_SEC)

    def _report(self, back: tuple[int, int], jumped: tuple[int, int]) -> None:
        # Only the log line is rate-limited: at most one per 0.5 s so a
        # pathological game cannot flood the log.  The callback must always run
        # so the restore counter stays accurate.
        now = time.monotonic()
        if now - self._last_log_at >= 0.5:
            self._last_log_at = now
            logger.info(
                f"背景挂机光标记卫： ({jumped[0]},{jumped[1]}) -> ({back[0]},{back[1]})"
            )
        if self._on_restore:
            try:
                self._on_restore(back, jumped)
            except Exception as exc:  # noqa: BLE001 - never let a callback kill the guard
                logger.debug(f"cursor guard callback failed: {exc}")
