"""Cross-platform process/window handle management.

ProcessHandler is a stateful wrapper around the native window handle for the
game process. All platform-specific operations are delegated to the
WindowManager obtained from the platform factory.
"""
import psutil
import time
from typing import Any, Optional

from whimbox.platform.factory import get_window_manager, get_path_manager
from whimbox.common.logger import logger


class ProcessHandler:
    """Manages a reference to a running game process.

    The *_native_handle* attribute is an opaque platform object:
    - Windows: an HWND integer (None when no valid window is found)
    - macOS: an NSRunningApplication instance (or None)
    """

    def __init__(self, process_name: Optional[str] = None, pid: Optional[int] = None,
                 window_titles: Optional[list] = None) -> None:
        self._mgr = get_window_manager()
        self.process_name = process_name
        self.pid = pid
        self.window_titles = window_titles or None
        self._native_handle: Any = None
        self._last_foreground_probe_at = 0.0

        if self.process_name is not None or self.pid is not None or self.window_titles:
            self.refresh_handle()

    # ------------------------------------------------------------------
    # Handle access
    # ------------------------------------------------------------------

    def get_handle(self) -> Any:
        """Return the native handle (HWND on Windows, NSRunningApplication on macOS)."""
        return self._native_handle

    def refresh_if_foreground_changed(self) -> None:
        """Rebind to another game instance only when it owns the foreground."""
        now = time.monotonic()
        if not self.process_name or now - self._last_foreground_probe_at < 1.0:
            return
        self._last_foreground_probe_at = now
        if not self._mgr.is_foreground(self._native_handle, self.pid):
            if self._mgr.has_foreground_process(self.process_name):
                self.refresh_handle()

    def refresh_handle(self) -> None:
        """Re-locate the process and update the native handle and PID.

        Rebinding order (matters for multi-instance setups, e.g. CN + global
        clients running at the same time):
        1. by the previously known PID (sticky, avoids silently switching
           to another instance of the same process name);
        2. by window title (self.window_titles), when configured;
        3. by process name only (legacy fallback).

        The final handle must be alive; a PID found only by process name is
        never retained when no live window backs it.
        """
        native_handle: Any = None
        source = 'none'

        if self.pid is not None:
            native_handle = self._mgr.find_process(self.process_name, self.pid)
            if not self._mgr.is_alive(native_handle):
                native_handle = None
            else:
                source = 'pid'

        if native_handle is None and self.window_titles:
            native_handle = self._mgr.find_window_by_title(self.window_titles)
            if self._mgr.is_alive(native_handle):
                source = 'title'
            else:
                native_handle = None

        if native_handle is None and self.process_name is not None:
            native_handle = self._mgr.find_process(self.process_name, None)
            if self._mgr.is_alive(native_handle):
                source = 'process_name'
            else:
                native_handle = None

        if source != 'none':
            logger.debug(f'绑定游戏窗口: 来源={source}, 句柄={native_handle}')

        if self._mgr.is_alive(native_handle):
            # Prefer the PID owned by the live window; never keep a name-only
            # leftover PID when no live handle exists (upstream bugfix).
            new_pid = self._mgr.get_pid(native_handle, None)
            if new_pid:
                self.pid = new_pid
        else:
            if self.process_name is not None:
                self.pid = None
            native_handle = None

        self._native_handle = native_handle

    # ------------------------------------------------------------------
    # Window state queries
    # ------------------------------------------------------------------

    def is_foreground(self) -> bool:
        return self._mgr.is_foreground(self._native_handle, self.pid)

    def is_minimized(self) -> bool:
        return self._mgr.is_minimized(self._native_handle)

    def is_alive(self) -> bool:
        return self._mgr.is_alive(self._native_handle)

    # ------------------------------------------------------------------
    # Server / region detection
    # ------------------------------------------------------------------

    def detect_server(self) -> Optional[str]:
        """Return the server/region ('cn'/'steam'/'global') of the bound process.

        Reads the game's ``product.db`` name (rename-proof). Returns None if the
        process is not running or its exe path cannot be resolved.
        """
        from whimbox.common.server import detect_server as _detect
        pid = self._get_process_pid()
        if pid is None:
            return None
        try:
            exe = psutil.Process(pid).exe()
        except Exception as exc:
            logger.debug(f'解析进程 exe 路径失败 (pid={pid}): {exc}')
            return None
        return _detect(exe)

    # ------------------------------------------------------------------
    # Instance binding / selection (multi-instance support)
    # ------------------------------------------------------------------
    # 这些方法全部在「原地」修改 HANDLE_OBJ 的 pid / _native_handle 状态，
    # 绝不重新赋值 HANDLE_OBJ 本身——其它模块按引用 import 了它。

    def _resolve_handle_for_pid(self, pid: int) -> Any:
        """Return the native handle for a specific PID (0 when not found)."""
        return self._mgr.find_process(self.process_name, pid)

    def bind_to_instance(self, pid: int) -> bool:
        """绑定到指定 PID 的运行实例。成功返回 True，实例不存在/已退出返回 False。"""
        hwnd = self._resolve_handle_for_pid(pid)
        if not self._mgr.is_alive(hwnd):
            self._native_handle = None
            self.pid = None
            return False
        self.pid = pid
        self._native_handle = hwnd
        logger.info(f'已绑定到指定实例: pid={pid}, 句柄={hwnd}')
        return True

    def unbind(self) -> None:
        """解除当前绑定（句柄置空）。"""
        self._native_handle = None
        self.pid = None

    def bind_to_server(self, server: str) -> bool:
        """绑定到某区服的默认实例（该区服下第一个运行实例）。命中返回 True。

        注：同一客户端二次启动会被游戏自身冲突弹窗挡住，故多开只发生在**不同**
        客户端之间——每个区服在任意时刻至多只有 1 个实例，这里取到的即该区服唯一实例。
        """
        for pid, _exe, srv in enumerate_game_instances(self.process_name):
            if srv == server:
                return self.bind_to_instance(pid)
        logger.warning(f'未找到区服实例: server={server}')
        return False

    def auto_bind(self, default_server: Optional[str] = None) -> str:
        """按运行实例数量自动选择绑定目标，返回选择模式字符串。

        模式：
        - 'no_instance'：0 个实例——解绑，控件应禁用。
        - 'single'     ：1 个实例——自动绑定，控件禁用（单选不可下拉）。
        - 'multi'      ：≥2 个实例——自动绑定到 default_server 区服的首个实例
                        （default_server 为空或该区服不存在时绑定首个实例）。
                        控件可下拉切换。

        注意：调用方（RPC/前端）在「有任务正在运行」时应禁止调用本方法，
        以免自动换绑打断在跑的脚本。
        """
        instances = list(enumerate_game_instances(self.process_name))
        if not instances:
            self._native_handle = None
            self.pid = None
            logger.info('未检测到任何游戏实例，已解绑')
            return 'no_instance'

        if len(instances) == 1:
            pid = instances[0][0]
            self.bind_to_instance(pid)
            return 'single'

        # ≥2 实例：优先绑定默认区服的首个实例
        ds = default_server or _get_default_server()
        if ds:
            for pid, _exe, srv in instances:
                if srv == ds:
                    self.bind_to_instance(pid)
                    return 'multi'
        # 回落：首个实例
        self.bind_to_instance(instances[0][0])
        return 'multi'

    def get_binding_info(self) -> dict:
        """返回当前绑定状态快照（供 RPC get_binding 使用）。"""
        alive = self.is_alive()
        title = None
        if alive:
            try:
                title = self._mgr.get_window_title(self._native_handle)
            except Exception:
                title = None
        return {
            'pid': self.pid,
            'handle': self._native_handle,
            'server': self.detect_server() if alive else None,
            'title': title,
            'alive': alive,
        }

    # ------------------------------------------------------------------
    # Window state mutations
    # ------------------------------------------------------------------

    def set_foreground(self) -> None:
        self._mgr.set_foreground(self._native_handle, self.pid, self.process_name)

    # ------------------------------------------------------------------
    # Process management
    # ------------------------------------------------------------------

    def _get_process_pid(self) -> Optional[int]:
        if not self.is_alive():
            return None
        pid = self._mgr.get_pid(self._native_handle, None)
        if pid:
            self.pid = pid
        return pid

    def close_handle(self) -> None:
        """Close the application gracefully, escalating to process termination."""
        pid = self._get_process_pid()
        process: Optional[psutil.Process] = None
        if pid is not None:
            try:
                process = psutil.Process(pid)
            except psutil.NoSuchProcess:
                process = None
            except Exception as exc:
                logger.warning(f"获取进程对象失败: {exc}")

        try:
            if self.is_alive():
                self._mgr.close(self._native_handle)
        except Exception as exc:
            logger.error(exc)

        for _ in range(10):
            if process is not None:
                try:
                    if not process.is_running():
                        self.refresh_handle()
                        return
                except psutil.NoSuchProcess:
                    self.refresh_handle()
                    return
                except Exception as exc:
                    logger.warning(f"检查进程状态失败: {exc}")
                    break
            elif not self.is_alive():
                self.refresh_handle()
                return
            time.sleep(0.2)

        if process is None:
            return

        try:
            logger.warning(f"进程未在等待时间内退出，尝试结束进程: pid={process.pid}")
            process.terminate()
            try:
                process.wait(timeout=2)
            except psutil.TimeoutExpired:
                logger.warning(f"进程未在超时内退出，强制结束: pid={process.pid}")
                process.kill()
                process.wait(timeout=2)
        except psutil.NoSuchProcess:
            pass
        except Exception as exc:
            logger.error(f"结束进程失败: {exc}")
        finally:
            self.refresh_handle()

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    def check_shape(self) -> tuple[bool, int, int]:
        """Return (valid, width, height) for the game window."""
        if not self.is_alive():
            return False, 0, 0
        width, height = self._mgr.get_window_size(self._native_handle, self.pid)
        if width <= 0:
            return False, 0, 0
        if 1.55 < width / height < 1.80:
            # 支持16:9和16:10分辨率
            # 有些用户在特定显示器和缩放下会生成奇怪的1920x1081分辨率，增加宽容度
            return True, width, height
        return False, width, height

    def get_window_rect(self) -> tuple[int, int, int, int]:
        """Return the client-area bounds as (x, y, width, height)."""
        if not self.is_alive():
            return 0, 0, 0, 0
        return self._mgr.get_window_rect(self._native_handle, self.pid)

    def get_window_scale_factor(self) -> float:
        """Return the native-pixel to logical-coordinate scale factor."""
        if not self.is_alive():
            return 1.0
        return self._mgr.get_window_scale_factor(self._native_handle, self.pid)


def _get_bind_window_titles() -> Optional[list]:
    """Resolve the configured window titles for title-based binding.

    Reads GlobalConfig when available; returns None (fall back to process-name
    binding) on any failure so that importing this module never breaks.
    """
    try:
        from whimbox.config.config import global_config
        if not global_config.get_bool('Whimbox', 'bind_by_window_title', True):
            return None
        custom = (global_config.get('Whimbox', 'window_title', '') or '').strip()
        if custom:
            return [custom]
        return get_path_manager().get_window_titles() or None
    except Exception as exc:
        logger.debug(f'读取窗口标题绑定配置失败，回退按进程名绑定: {exc}')
        return None


def _get_default_server() -> str:
    """读取「双开时默认绑定区服」配置，失败/未配置返回空串（=自动选首实例）。"""
    try:
        from whimbox.config.config import global_config
        return (global_config.get('Whimbox', 'default_server', '') or '').strip()
    except Exception as exc:
        logger.debug(f'读取默认区服配置失败，回退首实例: {exc}')
        return ''


HANDLE_OBJ = ProcessHandler(
    process_name=get_path_manager().get_process_name(),
    window_titles=_get_bind_window_titles(),
)


def enumerate_game_instances(process_name: Optional[str] = None):
    """Yield (pid, exe_path, server) tuples for EVERY running game process.

    The same executable name (``X6Game-Win64-Shipping.exe``) is shared by the
    CN / Steam / Global clients, so we tag each instance by server. This is the
    building block for multi-instance support that the original code lacked
    (find_process returned only the first match).
    """
    from whimbox.common.server import detect_server as _detect
    name = process_name or get_path_manager().get_process_name()
    for proc in psutil.process_iter(['pid', 'name', 'exe']):
        try:
            if proc.info.get('name') != name:
                continue
            exe = proc.info.get('exe') or ''
            yield proc.info['pid'], exe, _detect(exe)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue


def list_game_instances(process_name: Optional[str] = None) -> list:
    """返回所有运行实例的富信息列表（供前端下拉框消费）。

    每条为 dict: {pid, exe, server, title, handle, alive}。
    - title/handle/alive 来自 WindowManager（需要真实窗口，纯文件探测之外）
    - server 来自 detect_server（product.db 判定）
    """
    mgr = get_window_manager()
    name = process_name or get_path_manager().get_process_name()
    out: list = []
    for pid, exe, server in enumerate_game_instances(name):
        hwnd = mgr.find_process(name, pid)
        alive = mgr.is_alive(hwnd)
        title = mgr.get_window_title(hwnd) if alive else None
        out.append({
            'pid': pid,
            'exe': exe,
            'server': server,
            'title': title,
            'handle': hwnd,
            'alive': alive,
        })
    return out


if __name__ == '__main__':
    pass
