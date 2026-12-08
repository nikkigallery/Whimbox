"""Resize only the game's client area; never change desktop display modes."""
import time

import win32api
import win32con as c
import win32gui as gui
import win32process
from loguru import logger
from whimbox.common.task_resolution import ResolutionSafetyError
from whimbox.platform.factory import get_capture_manager

_FRAME = c.WS_CAPTION | c.WS_THICKFRAME
_FLAGS = c.SWP_NOZORDER | c.SWP_NOACTIVATE | c.SWP_FRAMECHANGED
_MODE_HINT = "请在游戏设置中切换为「全屏窗口」或「窗口」模式后重试。"
_FOCUS_HINT = "未能确认游戏窗口在前台，已停止任务。请切回游戏后重试。"


def _size(hwnd):
    l, t, r, b = gui.GetClientRect(hwnd)
    return r - l, b - t


def _check_display_mode(hwnd, bounds, target):
    # Fullscreen loses its TOPMOST flag on blur. Never count an unfocused sample.
    previous, streak = None, 0
    for _ in range(12):
        if gui.GetForegroundWindow() == hwnd:
            style = gui.GetWindowLong(hwnd, c.GWL_STYLE) & 0xffffffff
            ex = gui.GetWindowLong(hwnd, c.GWL_EXSTYLE) & 0xffffffff
            suspect = bool(ex & c.WS_EX_TOPMOST) and not (style & c.WS_POPUP)
            if suspect:
                _, _, w, h = gui.GetClientRect(hwnd)
                rect = (*gui.ClientToScreen(hwnd, (0, 0)), *gui.ClientToScreen(hwnd, (w, h)))
                suspect = all(abs(a - b) <= 2 for a, b in zip(rect, bounds))
            if gui.GetForegroundWindow() == hwnd:
                streak = streak + 1 if previous == suspect else 1
                previous = suspect
                if streak == 3:
                    if suspect:
                        logger.warning(f"跳过游戏窗口调整：目标={target} style={style:#x} exStyle={ex:#x}，疑似独占全屏")
                        raise ResolutionSafetyError("游戏处于「全屏模式」，请先将游戏改为「全屏窗口模式」或「窗口模式」后，再运行奇想盒")
                    return style, ex
            else:
                streak = 0
        else:
            streak = 0
        time.sleep(0.1)
    raise ResolutionSafetyError(_FOCUS_HINT)


def _wait_target_frames(hwnd, target, capture):
    start = time.monotonic()
    streak = 0
    last = "尚未获得截图"
    while time.monotonic() - start < 2:
        if gui.GetForegroundWindow() != hwnd:
            raise ResolutionSafetyError(_FOCUS_HINT)
        try:
            frame = capture() if _size(hwnd) == target else None
            size = None if frame is None else frame.shape[1::-1]
            if size == target and _size(hwnd) == target:
                if not streak:
                    first_ms = round((time.monotonic() - start) * 1000)
                streak += 1
                if streak == 2:
                    return first_ms
            else:
                streak = 0
            last = f"截图={size}"
        except (ValueError, TimeoutError) as exc:
            streak, last = 0, str(exc)
        time.sleep(0.05)
    logger.warning(f"游戏窗口调整未通过截图校验：目标={target} 客户区={_size(hwnd)} {last}")
    raise ResolutionSafetyError("调整后未能确认游戏画面与窗口尺寸一致，为避免误点击已停止任务。" + _MODE_HINT)


def resize_game_window(hwnd, pid, target):
    if win32process.GetWindowThreadProcessId(hwnd)[1] != pid or gui.GetClassName(hwnd) != "UnrealWindow":
        return
    original = _size(hwnd)
    if original == target or min(original) <= 0:
        return
    monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, c.MONITOR_DEFAULTTONEAREST))
    w, h = target
    bounds = monitor["Work"]
    if bounds[2] - bounds[0] < w or bounds[3] - bounds[1] < h:
        bounds = monitor["Monitor"]
    l, t, r, b = bounds
    if r - l < w or b - t < h:
        logger.info(f"当前显示器放不下 {w}×{h}，保留游戏原分辨率")
        return
    style, ex = _check_display_mode(hwnd, monitor["Monitor"], target)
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

    with get_capture_manager().resize_probe(hwnd, pid) as capture:
        if gui.GetForegroundWindow() != hwnd:
            raise ResolutionSafetyError(_FOCUS_HINT)
        try:
            if placement[1] == c.SW_SHOWMAXIMIZED:
                gui.ShowWindow(hwnd, c.SW_RESTORE)
            if frame:
                gui.SetWindowLong(hwnd, c.GWL_STYLE, gui.GetWindowLong(hwnd, c.GWL_STYLE) & ~_FRAME)
            gui.SetWindowPos(hwnd, 0, (l + r - w) // 2, (t + b - h) // 2, w, h, _FLAGS)
            ms = _wait_target_frames(hwnd, target, capture)
            logger.info(f"任务期间游戏客户区：{original[0]}×{original[1]} → {w}×{h}，截图校验通过，首帧={ms}ms style={style:#x} exStyle={ex:#x}")
            return restore
        except BaseException:
            restore()
            raise
