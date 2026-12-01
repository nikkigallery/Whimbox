"""Windows window management implementation using win32 APIs."""
from __future__ import annotations

import ctypes
import psutil
import time
from typing import Any, Optional

import win32api
import win32con
import win32gui
import win32process

from whimbox.core.interfaces import WindowManager
from whimbox.common.logger import logger


class WindowsWindowManager(WindowManager):
    """Implements WindowManager using win32 APIs."""

    def find_process(self, process_name: Optional[str], pid: Optional[int]) -> Optional[int]:
        """Return an HWND for the given process, or None."""
        if pid is not None:
            return self._get_hwnd_for_pid(pid)
        if process_name is not None:
            for proc in psutil.process_iter(['pid', 'name']):
                if proc.info['name'] == process_name:
                    return self._get_hwnd_for_pid(proc.info['pid'])
        return None

    def _get_hwnd_for_pid(self, pid: int) -> int:
        hwnds: list[int] = []

        def callback(hwnd: int, _: Any) -> bool:
            _, found_pid = win32process.GetWindowThreadProcessId(hwnd)
            if found_pid == pid and win32gui.IsWindowVisible(hwnd) and win32gui.GetParent(hwnd) == 0:
                hwnds.append(hwnd)
            return True

        win32gui.EnumWindows(callback, None)
        return hwnds[0] if hwnds else 0

    def find_window_by_title(self, title_list: list, class_name: Optional[str] = None) -> Optional[int]:
        """Locate a visible top-level window by title.

        Matching strategy: exact title match first (window titles of the game
        contain trailing spaces, e.g. '无限暖暖  '), then substring match as a
        fallback. *class_name*, when given, must also match (e.g. 'UnrealWindow').
        Returns the hwnd, or 0 when not found.
        """
        titles = [t for t in (title_list or []) if t]
        if not titles:
            return 0
        exact_hits: list[int] = []
        partial_hits: list[int] = []

        def callback(hwnd: int, _: Any) -> bool:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.GetParent(hwnd) != 0:
                return True
            if class_name:
                try:
                    if win32gui.GetClassName(hwnd) != class_name:
                        return True
                except Exception:
                    return True
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return True
            if title in titles:
                exact_hits.append(hwnd)
            elif any(t in title for t in titles):
                partial_hits.append(hwnd)
            return True

        win32gui.EnumWindows(callback, None)
        if exact_hits:
            return exact_hits[0]
        if partial_hits:
            logger.warning(f'窗口标题未精确匹配，使用包含匹配: {[win32gui.GetWindowText(h) for h in partial_hits[:3]]}')
            return partial_hits[0]
        return 0

    def get_window_title(self, native_handle: Any) -> Optional[str]:
        """Return the visible window title text for an HWND, or None."""
        hwnd: int = native_handle or 0
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        try:
            title = win32gui.GetWindowText(hwnd)
            return title or None
        except Exception as exc:
            logger.debug(f'读取窗口标题失败 (hwnd={hwnd}): {exc}')
            return None

    def get_pid(self, native_handle: Any, process_name: Optional[str]) -> Optional[int]:
        hwnd: int = native_handle or 0
        if hwnd and win32gui.IsWindow(hwnd):
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid:
                    return pid
            except Exception as exc:
                logger.warning(f'通过窗口句柄获取进程ID失败: {exc}')
        if process_name:
            for proc in psutil.process_iter(['pid', 'name']):
                if proc.info['name'] == process_name:
                    return proc.info['pid']
        return None

    def is_foreground(self, native_handle: Any, pid: Optional[int]) -> bool:
        return bool(native_handle) and win32gui.GetForegroundWindow() == native_handle

    def is_minimized(self, native_handle: Any) -> bool:
        return bool(native_handle) and win32gui.IsIconic(native_handle)

    def set_foreground(self, native_handle: Any, pid: Optional[int], process_name: Optional[str]) -> None:
        hwnd: int = native_handle or 0

        def _activate(h: int) -> None:
            if win32gui.IsIconic(h):
                win32gui.ShowWindow(h, win32con.SW_RESTORE)

            fg_hwnd = win32gui.GetForegroundWindow()
            current_tid = win32api.GetCurrentThreadId()
            target_tid, _ = win32process.GetWindowThreadProcessId(h)
            fg_tid = 0
            if fg_hwnd:
                fg_tid, _ = win32process.GetWindowThreadProcessId(fg_hwnd)

            attached_fg = False
            attached_target = False

            def _safe_attach(src: int, dst: int, attach: bool, label: str) -> bool:
                if not src or not dst or src == dst:
                    return False
                try:
                    win32process.AttachThreadInput(src, dst, attach)
                    return True
                except Exception as exc:
                    logger.warning(f'AttachThreadInput {label} failed: {exc}')
                    return False

            try:
                attached_fg = _safe_attach(current_tid, fg_tid, True, 'foreground')
                attached_target = _safe_attach(current_tid, target_tid, True, 'target')
                win32gui.SetForegroundWindow(h)
            finally:
                if attached_target:
                    _safe_attach(current_tid, target_tid, False, 'target-detach')
                if attached_fg:
                    _safe_attach(current_tid, fg_tid, False, 'foreground-detach')

        try:
            if not self.is_alive(hwnd):
                raise Exception('游戏窗口不存在')
            _activate(hwnd)
            if self.is_foreground(hwnd, pid):
                return
            raise Exception('无法将游戏窗口前置')
        except Exception as exc:
            logger.error(exc)
            raise Exception('游戏窗口前置失败')

    def is_alive(self, native_handle: Any) -> bool:
        return bool(native_handle) and win32gui.IsWindow(native_handle)

    def close(self, native_handle: Any) -> None:
        if native_handle and self.is_alive(native_handle):
            try:
                win32gui.PostMessage(native_handle, win32con.WM_CLOSE, 0, 0)
            except Exception as exc:
                logger.error(exc)

    def get_window_size(self, native_handle: Any, pid: Optional[int]) -> tuple[int, int]:
        hwnd: int = native_handle or 0
        if not hwnd:
            return 0, 0
        try:
            _, _, width, height = win32gui.GetClientRect(hwnd)
            return width, height
        except Exception:
            return 0, 0

    def get_window_rect(self, native_handle: Any, pid: Optional[int]) -> tuple[int, int, int, int]:
        hwnd: int = native_handle or 0
        if not hwnd:
            return 0, 0, 0, 0
        try:
            rect = win32gui.GetClientRect(hwnd)
            left, top = win32gui.ClientToScreen(hwnd, (rect[0], rect[1]))
            width = rect[2] - rect[0]
            height = rect[3] - rect[1]
            return left, top, width, height
        except Exception:
            return 0, 0, 0, 0

    def get_window_scale_factor(self, native_handle: Any, pid: Optional[int]) -> float:
        hwnd: int = native_handle or 0
        if not hwnd:
            return 1.0
        try:
            get_dpi_for_window = ctypes.windll.user32.GetDpiForWindow
            get_dpi_for_window.argtypes = [ctypes.c_void_p]
            get_dpi_for_window.restype = ctypes.c_uint
            dpi = int(get_dpi_for_window(hwnd))
            return dpi / 96.0 if dpi > 0 else 1.0
        except Exception:
            return 1.0

    def client_to_screen(self, native_handle: Any, x: int, y: int) -> tuple[int, int]:
        return win32gui.ClientToScreen(native_handle, (x, y))
