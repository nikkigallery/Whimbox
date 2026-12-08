"""Lifetime of a temporary game-window resize, shared by synchronous subtasks."""
import sys
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar

_active = ContextVar("automation_window_session", default=None)


DEFAULT_TARGET = (1920, 1080)
_MACRO_TARGETS = {"16:9": DEFAULT_TARGET, "16:10": (1920, 1200)}


class ResolutionSafetyError(RuntimeError):
    """Abort the whole automation without retrying or navigating during cleanup."""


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
        # Window identity -> whether its original placement has a restore callback.
        token = _active.set((target, {}, cleanup))
        try:
            yield
        finally:
            _active.reset(token)


def has_resolution_session():
    return _active.get() is not None


def prepare_game_resolution(*, entered_game=False, recheck=False):
    session = _active.get()
    if session is None:
        return
    from whimbox.common.handle_lib import HANDLE_OBJ
    from whimbox.platform.windows.task_resolution import resize_game_window
    hwnd, pid = HANDLE_OBJ.get_handle(), HANDLE_OBJ.pid
    if not hwnd or not pid or not HANDLE_OBJ.is_alive() or HANDLE_OBJ.is_minimized():
        return
    target, attempted, cleanup = session
    key = (hwnd, pid)
    if recheck or key not in attempted:
        # A live HWND can still belong to the splash/login screen. Do not consume
        # the session's one resize attempt until the game has applied its settings.
        if not entered_game:
            from whimbox.ui.ui import ui_control
            if not ui_control.is_valid_page():
                return
        try:
            restore = resize_game_window(hwnd, pid, target)
            if restore and not attempted.get(key):
                cleanup.callback(restore)
            attempted[key] = bool(restore) or attempted.get(key, False)
        except ResolutionSafetyError:
            raise
        except Exception as exc:
            raise ResolutionSafetyError(f"无法安全调整游戏窗口，已停止任务。请检查游戏窗口或使用窗口模式后重试：{exc}") from exc
