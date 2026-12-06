"""Detect the mini-game's "挑战失败" panel and click "退出" to recover.

The game window resizes with the user's display, so a fixed click point is
unreliable.  We match a small template of the "退出" button with cv2 at
several scales, then (only on failure) borrow the foreground once to send a
real mouse click.  Everything else in the background task stays fully
background; this is the single documented exception.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from whimbox.common.logger import logger

# __file__ = <root>/whimbox/interaction/bg_failure_recovery.py
TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1] / "assets" / "imgs" / "shuttle_exit_button.png"
)
# Width of the window the template was captured from (1282x832 screenshot).
TEMPLATE_BASE_WIDTH = 1282
MATCH_THRESHOLD = 0.80


def find_exit_button(
    frame: np.ndarray,
    threshold: float = MATCH_THRESHOLD,
    window_width: int | None = None,
):
    """Locate the "退出" button in a BGR window frame.

    Returns ``(center_x, center_y, score, scale)`` in frame coordinates, or
    ``None`` when the button is not visible.  The template is resized across a
    narrow scale band around the window/template width ratio, which covers the
    different window sizes users run the game at.
    """
    template = cv2.imread(str(TEMPLATE_PATH), cv2.IMREAD_COLOR)
    if template is None:
        logger.warning(f"exit-button template missing: {TEMPLATE_PATH}")
        return None
    if frame is None or frame.size == 0:
        return None

    width = window_width or frame.shape[1]
    base_scale = width / TEMPLATE_BASE_WIDTH
    # Search +-25% around the expected ratio, 11 steps; enough for DPI/window
    # differences without the cost of a full multi-scale sweep.
    scales = np.linspace(base_scale * 0.75, base_scale * 1.25, 11)
    best: tuple[float, int, int, float] | None = None
    fh, fw = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    for scale in scales:
        tw = max(10, int(round(template.shape[1] * scale)))
        th = max(10, int(round(template.shape[0] * scale)))
        if tw >= fw or th >= fh:
            continue
        tpl = cv2.resize(template, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(gray, cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if best is None or mx > best[0]:
            best = (float(mx), loc[0] + tw // 2, loc[1] + th // 2, float(scale))
    if best is None or best[0] < threshold:
        return None
    score, cx, cy, scale = best
    logger.debug(f"exit button match: score={score:.3f} at=({cx},{cy}) scale={scale:.3f}")
    return cx, cy, score, scale


def click_at_window(hwnd: int, cx: int, cy: int, label: str = "button") -> bool:
    """Borrow the foreground ONCE and left-click a point, then restore it.

    ``cx``/``cy`` are window-relative frame coordinates; the window rectangle
    includes the title bar, matching what ``grab_frame()`` returns.  Used for
    both the "退出" button after a failed round and "现在就开始游戏吧" on the
    first NPC dialogue.
    """
    import time

    import win32api
    import win32con
    import win32gui

    if not hwnd or not win32gui.IsWindow(hwnd):
        logger.warning(f"cannot click {label}: invalid hwnd={hwnd}")
        return False
    rect = win32gui.GetWindowRect(hwnd)
    screen_x = rect[0] + int(cx)
    screen_y = rect[1] + int(cy)
    previous = win32gui.GetForegroundWindow()
    borrowed = False
    try:
        if previous != hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            borrowed = True
            time.sleep(0.2)
        win32api.SetCursorPos((screen_x, screen_y))
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.08)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        logger.info(f"clicked {label} at ({screen_x},{screen_y}) borrowed_fg={borrowed}")
        return True
    except Exception as exc:  # pragma: no cover - Win32 guard
        logger.warning(f"failed to click {label}: {exc}")
        return False
    finally:
        if borrowed and previous and win32gui.IsWindow(previous):
            try:
                win32gui.SetForegroundWindow(previous)
            except Exception:
                pass


def click_exit_button(hwnd: int, cx: int, cy: int) -> bool:
    """Backwards-compatible alias for clicking the 退出 button."""
    return click_at_window(hwnd, cx, cy, label="exit button")
