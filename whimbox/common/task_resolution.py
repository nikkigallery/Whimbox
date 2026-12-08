"""Lifetime of a temporary game-window resize, shared by synchronous subtasks."""
import sys
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar

from loguru import logger

_active = ContextVar("automation_window_session", default=None)


DEFAULT_TARGET = (1920, 1080)
_MACRO_TARGETS = {"16:9": DEFAULT_TARGET, "16:10": (1920, 1200)}


def macro_resolution_session(aspect_ratio):
    target = _MACRO_TARGETS.get(aspect_ratio)
    return resolution_session(target) if target else nullcontext()


@contextmanager
def resolution_session(target=DEFAULT_TARGET):
    parent = _active.get()
    if sys.platform != "win32" or (parent is not None and parent[0] == target):
        yield
        return
    with ExitStack() as cleanup:
        token = _active.set((target, set(), cleanup))
        try:
            yield
        finally:
            _active.reset(token)


def has_resolution_session():
    return _active.get() is not None


def prepare_game_resolution(*, entered_game=False):
    session = _active.get()
    if session is None:
        return
    from whimbox.common.handle_lib import HANDLE_OBJ
    from whimbox.platform.windows.task_resolution import resize_game_window
    hwnd, pid = HANDLE_OBJ.get_handle(), HANDLE_OBJ.pid
    if not hwnd or not pid or not HANDLE_OBJ.is_alive() or HANDLE_OBJ.is_minimized():
        return
    target, attempted, cleanup = session
    if (hwnd, pid) not in attempted:
        # A live HWND can still belong to the splash/login screen. Do not consume
        # the session's one resize attempt until the game has applied its settings.
        if not entered_game:
            from whimbox.ui.ui import ui_control
            if not ui_control.is_valid_page():
                return
        attempted.add((hwnd, pid))
        try:
            restore = resize_game_window(hwnd, pid, target)
            if restore:
                cleanup.callback(restore)
        except Exception as exc:
            logger.warning(f"无法临时调整游戏窗口，将按原分辨率检查：{exc}")
