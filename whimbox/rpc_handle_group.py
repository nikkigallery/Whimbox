"""RPC 方法组：游戏实例 / 绑定选择。

Whimbox 后端是「服务 + 前端」架构，区服/实例选择是**全局状态**（全 app 共享同一个
HANDLE_OBJ 单例），因此只该有「一个全局控件」（前端 app 外壳 / 顶栏），不是每个分界面各放一个。
本组方法即该全局控件在后端侧的接口。

绑定变更类方法（bind_instance / bind_server / auto_bind）在「有任务正在运行」时一律拒绝，
以免自动换绑打断在跑的脚本——这是用户明确要求的硬性约束。

推送由 rpc_server._game_instance_watcher 负责：仅在当前无有效绑定且空闲时愈合式 auto_bind，
实例变化时通过 event.game_instances_changed 广播（前端据此刷新下拉框 / 控件可用态）。
"""
from __future__ import annotations

from typing import Any, Dict, List

from whimbox.common.handle_lib import HANDLE_OBJ, list_game_instances
from whimbox.rpc_common import UNHANDLED
from whimbox.task_manager import task_manager


# 区服 -> 中文展示名（前端下拉框用）
SERVER_LABELS: Dict[str, str] = {
    'cn': '国服',
    'steam': 'Steam 服',
    'global': '国际服',
    'bilibili': 'B 服',
}


def server_label(server: str) -> str:
    return SERVER_LABELS.get(server, server or '未知')


def suggest_bind_mode(instances: List[Dict[str, Any]]) -> str:
    """根据实例数量返回绑定模式（纯函数，不修改任何状态）：

    - 'no_instance'：0 个实例——控件应禁用，显示「未检测到游戏」。
    - 'single'     ：1 个实例——自动绑定，控件禁用（单选不可下拉）。
    - 'multi'      ：≥2 个实例——自动绑定默认区服首个实例，控件可下拉切换。
    """
    if not instances:
        return 'no_instance'
    if len(instances) == 1:
        return 'single'
    return 'multi'


def instances_signature(instances: List[Dict[str, Any]]) -> str:
    """生成实例集合的稳定签名，用于检测「是否发生变化」。

    包含 pid + server + alive，排序后拼接，因此实例集合的增删、某个实例
    退出(alive 翻转)都会被识别为变化并触发广播。
    """
    parts: List[str] = []
    for it in sorted(instances, key=lambda x: x.get('pid') or 0):
        parts.append(f"{it.get('pid')}:{it.get('server')}:{it.get('alive')}")
    return '|'.join(parts)


def _enrich_instance(it: Dict[str, Any]) -> Dict[str, Any]:
    """给实例补上 server_label，前端下拉框直接消费，无需各端维护映射。"""
    it = dict(it)
    it['server_label'] = server_label(it.get('server'))
    return it


def _enrich_binding(b: Dict[str, Any]) -> Dict[str, Any]:
    """给绑定快照补上 server_label。"""
    b = dict(b)
    b['server_label'] = server_label(b.get('server'))
    return b


def _guard_no_active_task() -> None:
    """绑定变更护栏：有任务（PENDING/RUNNING）在跑时拒绝切换绑定。"""
    if task_manager.has_active():
        raise ValueError('有任务正在运行，无法切换绑定（会打断在跑的脚本），请先停止任务')


def handle_handle_method(method: str, params: Dict[str, Any]) -> Any:
    if method == 'handle.list_instances':
        return [_enrich_instance(it) for it in list_game_instances()]

    if method == 'handle.get_binding':
        return _enrich_binding(HANDLE_OBJ.get_binding_info())

    if method == 'handle.bind_instance':
        pid = params.get('pid')
        if not isinstance(pid, int) or pid <= 0:
            raise ValueError('pid (正整数) 为必填')
        _guard_no_active_task()
        ok = HANDLE_OBJ.bind_to_instance(pid)
        return {'ok': ok, 'binding': _enrich_binding(HANDLE_OBJ.get_binding_info())}

    if method == 'handle.bind_server':
        server = params.get('server')
        if not isinstance(server, str) or not server:
            raise ValueError('server 为必填')
        _guard_no_active_task()
        ok = HANDLE_OBJ.bind_to_server(server)
        return {'ok': ok, 'binding': _enrich_binding(HANDLE_OBJ.get_binding_info())}

    if method == 'handle.auto_bind':
        default_server = params.get('default_server')
        if default_server is not None and not isinstance(default_server, str):
            raise ValueError('default_server 必须为字符串')
        _guard_no_active_task()
        mode = HANDLE_OBJ.auto_bind(default_server)
        return {'mode': mode, 'binding': _enrich_binding(HANDLE_OBJ.get_binding_info())}

    if method == 'handle.unbind':
        _guard_no_active_task()
        HANDLE_OBJ.unbind()
        return {'ok': True, 'binding': _enrich_binding(HANDLE_OBJ.get_binding_info())}

    return UNHANDLED
