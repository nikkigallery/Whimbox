"""Background keyboard injection for games that accept window messages.

``keybd_event`` (used by the normal foreground automation) steals focus.
These helpers target one specific window via ``PostMessage`` and include the
hardware scan code, which is required for UE games to accept the key while
the window is unfocused or fully occluded.

Verified on Infinity Nikki (UE5):
  * WM_KEYDOWN / WM_KEYUP + non-zero scan code -> accepted in background
  * mouse WM_LBUTTONDOWN etc. -> ignored (UE uses RawInput for mouse)

This module is intentionally separate from the platform InputManager so the
foreground automation path stays untouched.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import win32con
import win32gui

_user32 = ctypes.windll.user32
_user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
_user32.MapVirtualKeyW.restype = wintypes.UINT


def scan_code(vk: int) -> int:
    """Return the hardware scan code for a virtual key code."""
    return int(_user32.MapVirtualKeyW(vk, 0))


def post_key_bg(hwnd: int, vk: int, down: bool | None = None, hold: float = 0.05) -> None:
    """Send a key event to ``hwnd`` without changing foreground.

    Args:
        hwnd: target window handle (must be non-zero).
        vk: virtual key code, e.g. ``0x46`` for F.
        down: ``True`` = key down, ``False`` = key up, ``None`` = full tap.
        hold: seconds between down and up for a tap.
    """
    if not hwnd:
        raise ValueError("post_key_bg requires a non-zero hwnd")
    scan = scan_code(vk)
    lparam_down = (scan << 16) | 0x00000001
    lparam_up = (scan << 16) | 0xC0000001
    if down is True:
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, lparam_down)
    elif down is False:
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, lparam_up)
    elif down is None:
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, lparam_down)
        time.sleep(hold)
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, lparam_up)
    else:
        raise ValueError("down must be True, False or None")
