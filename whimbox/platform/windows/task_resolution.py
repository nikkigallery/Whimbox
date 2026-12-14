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


def _rect_on_screen(rect):
    if not rect or len(rect) != 4:
        return False
    l, t, r, b = rect
    rw, rh = r - l, b - t
    if rw <= 0 or rh <= 0:
        return False
    try:
        mon = win32api.GetMonitorInfo(
            win32api.MonitorFromRect(rect, c.MONITOR_DEFAULTTONEAREST)
        )["Monitor"]
    except Exception:
        return False
    ix = max(0, min(r, mon[2]) - max(l, mon[0]))
    iy = max(0, min(b, mon[3]) - max(t, mon[1]))
    return ix >= min(rw, 100) and iy >= min(rh, 100)


def _safe_restore_rect(saved_rect, hwnd, *, borderless):
    if saved_rect and len(saved_rect) == 4 and _rect_on_screen(saved_rect):
        return saved_rect
    try:
        monitor = win32api.GetMonitorInfo(
            win32api.MonitorFromWindow(hwnd, c.MONITOR_DEFAULTTONEAREST)
        )
    except Exception:
        return None
    rw = (saved_rect[2] - saved_rect[0]) if saved_rect and len(saved_rect) == 4 else 0
    rh = (saved_rect[3] - saved_rect[1]) if saved_rect and len(saved_rect) == 4 else 0
    bounds = monitor["Monitor"] if borderless else monitor["Work"]
    bw, bh = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if not borderless and (bw < rw or bh < rh):
        mon_bounds = monitor["Monitor"]
        if mon_bounds[2] - mon_bounds[0] >= rw and mon_bounds[3] - mon_bounds[1] >= rh:
            bounds = mon_bounds
            bw, bh = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if bw <= 0 or bh <= 0:
        return None
    w = min(rw, bw) if rw > 0 else bw
    h = min(rh, bh) if rh > 0 else bh
    x = bounds[0] + (bw - w) // 2
    y = bounds[1] + (bh - h) // 2
    return (x, y, x + w, y + h)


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
    saved_rect = gui.GetWindowRect(hwnd)
    frame = gui.GetWindowLong(hwnd, c.GWL_STYLE) & _FRAME

    def restore():
        try:
            if not gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                return
            if frame:
                cur_style = gui.GetWindowLong(hwnd, c.GWL_STYLE)
                gui.SetWindowLong(hwnd, c.GWL_STYLE, (cur_style & ~_FRAME) | frame | c.WS_VISIBLE)
                gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, _FLAGS | c.SWP_NOMOVE | c.SWP_NOSIZE)

            show_cmd = placement[1]
            if show_cmd == c.SW_SHOWMAXIMIZED:
                gui.SetWindowPlacement(hwnd, placement)
                if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
                    gui.ShowWindow(hwnd, c.SW_SHOWMAXIMIZED)
                if not gui.IsZoomed(hwnd) or not _rect_on_screen(gui.GetWindowRect(hwnd)):
                    safe = _safe_restore_rect(saved_rect, hwnd, borderless=not frame)
                    if safe is not None:
                        sl, st, sr, sb = safe
                        gui.SetWindowPos(hwnd, 0, sl, st, sr - sl, sb - st, _FLAGS)
            else:
                safe = _safe_restore_rect(saved_rect, hwnd, borderless=not frame)
                if safe is not None:
                    if safe != saved_rect:
                        logger.warning(f"原窗口位置 {saved_rect} 不在当前可见显示器内，已调整为 {safe}")
                    sl, st, sr, sb = safe
                    gui.SetWindowPos(hwnd, 0, sl, st, sr - sl, sb - st, _FLAGS)
                    if safe == saved_rect:
                        actual = _size(hwnd)
                        if actual != original and min(actual) > 0:
                            dw, dh = original[0] - actual[0], original[1] - actual[1]
                            if abs(dw) <= 32 and abs(dh) <= 64 and (sr - sl + dw) > 0 and (sb - st + dh) > 0:
                                gui.SetWindowPos(hwnd, 0, sl, st, sr - sl + dw, sb - st + dh, _FLAGS)
                else:
                    safe_placement = (placement[0], c.SW_SHOWNORMAL, placement[2], placement[3], placement[4])
                    gui.SetWindowPlacement(hwnd, safe_placement)

            if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
                gui.ShowWindow(
                    hwnd,
                    c.SW_SHOWMAXIMIZED if show_cmd == c.SW_SHOWMAXIMIZED else c.SW_SHOWNOACTIVATE,
                )
            final_rect = gui.GetWindowRect(hwnd)
            if not _rect_on_screen(final_rect):
                safe = _safe_restore_rect(saved_rect, hwnd, borderless=not frame)
                if safe is not None:
                    logger.warning(f"恢复后窗口落到可见区域外 {final_rect}，已拉回 {safe}")
                    sl, st, sr, sb = safe
                    gui.SetWindowPos(hwnd, 0, sl, st, sr - sl, sb - st, _FLAGS)
                    final_rect = gui.GetWindowRect(hwnd)
            logger.info(
                f"已恢复游戏窗口：showCmd={show_cmd} 原区域={saved_rect} 恢复后={final_rect} "
                f"客户区={_size(hwnd)} visible={bool(gui.IsWindowVisible(hwnd))} iconic={bool(gui.IsIconic(hwnd))}"
            )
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
            logger.info(
                f"任务期间游戏客户区：{original[0]}×{original[1]} → {w}×{h}，截图校验通过，"
                f"首帧={ms}ms style={style:#x} exStyle={ex:#x} showCmd={placement[1]} rect={saved_rect}"
            )
            return restore
        except BaseException:
            restore()
            raise
