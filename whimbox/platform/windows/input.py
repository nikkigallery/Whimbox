"""Windows input injection using win32api / virtual key codes."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import string
from typing import Optional

import win32api
import win32con
import win32gui

from whimbox.core.interfaces import InputManager
from whimbox.interaction.vkcode import VK_CODE

VkKeyScanA = ctypes.windll.user32.VkKeyScanA


class WindowsInputManager(InputManager):
    """Injects mouse and keyboard events via win32api."""

    WHEEL_DELTA = 120
    SPI_GETWHEELSCROLLLINES = 0x0068
    DEFAULT_WHEEL_SCROLL_LINES = 3
    WHEEL_PAGESCROLL = 0xFFFFFFFF

    _BUTTON_DOWN = {
        'left': win32con.MOUSEEVENTF_LEFTDOWN,
        'right': win32con.MOUSEEVENTF_RIGHTDOWN,
        'middle': win32con.MOUSEEVENTF_MIDDLEDOWN,
    }
    _BUTTON_UP = {
        'left': win32con.MOUSEEVENTF_LEFTUP,
        'right': win32con.MOUSEEVENTF_RIGHTUP,
        'middle': win32con.MOUSEEVENTF_MIDDLEUP,
    }

    def mouse_down(self, button: str, x: Optional[int] = None, y: Optional[int] = None) -> None:
        win32api.mouse_event(self._BUTTON_DOWN[button], 0, 0, 0, 0)

    def mouse_up(self, button: str, x: Optional[int] = None, y: Optional[int] = None) -> None:
        win32api.mouse_event(self._BUTTON_UP[button], 0, 0, 0, 0)

    def _get_wheel_scroll_lines(self) -> int:
        lines = wintypes.UINT(0)
        try:
            ok = ctypes.windll.user32.SystemParametersInfoW(
                self.SPI_GETWHEELSCROLLLINES,
                0,
                ctypes.byref(lines),
                0,
            )
        except Exception:
            return self.DEFAULT_WHEEL_SCROLL_LINES
        if not ok or lines.value == 0:
            return self.DEFAULT_WHEEL_SCROLL_LINES
        return int(lines.value)

    def _normalize_wheel_delta(self, distance: int) -> int:
        if distance == 0:
            return 0
        sign = 1 if distance > 0 else -1
        scroll_lines = self._get_wheel_scroll_lines()
        if scroll_lines == self.WHEEL_PAGESCROLL:
            return sign * self.WHEEL_DELTA
        scaled = round(
            distance * self.WHEEL_DELTA * self.DEFAULT_WHEEL_SCROLL_LINES / scroll_lines
        )
        return sign * max(self.WHEEL_DELTA, abs(scaled))

    def mouse_scroll(self, distance: int) -> None:
        wheel_delta = self._normalize_wheel_delta(distance)
        if wheel_delta == 0:
            return
        win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)

    def mouse_move_relative(self, dx: int, dy: int) -> None:
        win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, dx, dy)

    def mouse_set_pos(self, x: int, y: int) -> None:
        win32api.SetCursorPos((x, y))

    def mouse_get_pos(self) -> tuple[int, int]:
        return win32api.GetCursorPos()

    def key_event(self, key: str, down: bool) -> None:
        key_name = key.lower()
        vk_code = self.get_virtual_keycode(key)
        if key_name == 'shift':
            sc = win32api.MapVirtualKey(win32con.VK_SHIFT, 0)
        elif key_name == 'right_control':
            sc = win32api.MapVirtualKey(vk_code, 0)
        else:
            sc = 0
        flags = win32con.KEYEVENTF_EXTENDEDKEY if key_name == 'right_control' else 0
        if not down:
            flags |= win32con.KEYEVENTF_KEYUP
        win32api.keybd_event(vk_code, sc, flags, 0)

    def get_virtual_keycode(self, key: str) -> int:
        if len(key) == 1 and key in string.printable:
            return VkKeyScanA(ord(key)) & 0xFF
        return VK_CODE[key.lower()]
