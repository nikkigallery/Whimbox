"""Resize only the game's client area; never change desktop display modes."""
import time

import win32api
import win32con as c
import win32gui as gui
import win32process
from loguru import logger

TARGET = (1920, 1080)
_FRAME = c.WS_CAPTION | c.WS_THICKFRAME
_FLAGS = c.SWP_NOZORDER | c.SWP_NOACTIVATE | c.SWP_FRAMECHANGED


def _size(hwnd):
    l, t, r, b = gui.GetClientRect(hwnd)
    return r - l, b - t


def resize_game_window(hwnd, pid):
    if win32process.GetWindowThreadProcessId(hwnd)[1] != pid or gui.GetClassName(hwnd) != "UnrealWindow":
        return
    original = _size(hwnd)
    if original == TARGET or min(original) <= 0:
        return
    monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, c.MONITOR_DEFAULTTONEAREST))
    w, h = TARGET
    bounds = monitor["Work"]
    if bounds[2] - bounds[0] < w or bounds[3] - bounds[1] < h:
        bounds = monitor["Monitor"]
    l, t, r, b = bounds
    if r - l < w or b - t < h:
        logger.info("当前显示器放不下 1920×1080，保留游戏原分辨率")
        return
    placement = gui.GetWindowPlacement(hwnd)
    frame = gui.GetWindowLong(hwnd, c.GWL_STYLE) & _FRAME

    def restore():
        try:
            if not gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                return
            if frame:
                style = gui.GetWindowLong(hwnd, c.GWL_STYLE)
                gui.SetWindowLong(hwnd, c.GWL_STYLE, (style & ~_FRAME) | frame)
                gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, _FLAGS | c.SWP_NOMOVE | c.SWP_NOSIZE)
            gui.SetWindowPlacement(hwnd, placement)
        except Exception as exc:
            logger.warning(f"未能恢复游戏窗口：{exc}")

    try:
        if placement[1] == c.SW_SHOWMAXIMIZED:
            gui.ShowWindow(hwnd, c.SW_RESTORE)
        if frame:
            gui.SetWindowLong(hwnd, c.GWL_STYLE, gui.GetWindowLong(hwnd, c.GWL_STYLE) & ~_FRAME)
        gui.SetWindowPos(hwnd, 0, (l + r - w) // 2, (t + b - h) // 2, w, h, _FLAGS)
        # Unreal can process a resize and immediately override it. Check settled client pixels.
        for _ in range(12):
            time.sleep(0.05)
            if _size(hwnd) == TARGET:
                time.sleep(0.1)
                if _size(hwnd) == TARGET:
                    logger.info(f"任务期间游戏客户区：{original[0]}×{original[1]} → 1920×1080")
                    return restore
        raise RuntimeError(f"游戏客户区仍为 {_size(hwnd)}，请检查是否为独占全屏")
    except BaseException:
        restore()
        raise
