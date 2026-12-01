#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""最小 RPC 服务（仅用于快速验证前端「区服/实例绑定」控件）。

与官方 `python -m whimbox.main` 的区别：
- 不加载插件、不启动 AI agent、不依赖 langchain / cv2 / PyQt5 等重型依赖；
- 只挂载 handle.* 绑定相关 RPC + event.game_instances_changed 推送；
- 不需要管理员权限（不调用 _prepare 的前台/权限检查）；
- 前端其它功能（agent 对话、一条龙、运行脚本等）在此模式下返回 method not found，
  属预期行为——要完整功能请改用官方启动方式。

启动：
    cd I:/Projects/Whimbox
    python run_rpc_min.py
    # 或显式用已装好依赖的受管环境：
    # C:/Users/Administrator/.workbuddy/binaries/python/envs/default/Scripts/python.exe run_rpc_min.py
"""
import asyncio
import json

from whimbox.common.cvars import RPC_CONFIG
from whimbox.common.handle_lib import HANDLE_OBJ, list_game_instances
from whimbox.common.logger import logger
from whimbox.rpc_handle_group import (
    _enrich_binding,
    _enrich_instance,
    handle_handle_method,
    instances_signature,
    suggest_bind_mode,
)
from whimbox.task_manager import task_manager

import websockets

_clients: set = set()
_locks: dict = {}


async def _broadcast(method: str, params) -> None:
    payload = json.dumps(
        {"jsonrpc": "2.0", "method": method, "params": params}, ensure_ascii=False
    )
    dead = set()
    for ws in list(_clients):
        try:
            await ws.send(payload)
        except Exception:
            dead.add(ws)
    for ws in dead:
        _clients.discard(ws)
        _locks.pop(ws, None)


def _notify(method: str, params) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    asyncio.create_task(_broadcast(method, params))


async def _handle_message(raw: str):
    try:
        msg = json.loads(raw)
    except Exception:
        return None
    method = msg.get("method")
    params = msg.get("params") or {}
    req_id = msg.get("id")
    if not method:
        return None  # 忽略入站通知
    if str(method).startswith("handle."):
        try:
            result = handle_handle_method(method, params)
            if req_id is not None:
                return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:  # noqa: BLE001
            if req_id is not None:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32000, "message": str(exc)},
                }
        return None
    # 其它方法组未在最小模式挂载（如 agent.* / background.* / script.*）
    if req_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32601,
                "message": f"method not found (minimal mode): {method}",
            },
        }
    return None


async def _ws_handler(websocket) -> None:
    _clients.add(websocket)
    _locks[websocket] = asyncio.Lock()
    try:
        async for message in websocket:
            resp = await _handle_message(message)
            if resp is not None:
                await websocket.send(json.dumps(resp, ensure_ascii=False))
    finally:
        _clients.discard(websocket)
        _locks.pop(websocket, None)


async def _game_instance_watcher() -> None:
    """后台轮询游戏实例变化，愈合式维护绑定并广播（逻辑同 rpc_server._game_instance_watcher）。

    - 每 ~3s 检测一次；仅在「当前无有效绑定」且「无任务在跑」时自动 auto_bind/unbind，
      绝不把有效绑定切走（不误伤在跑脚本）。
    - 实例集合变化即广播 event.game_instances_changed（前端据此刷新下拉/可用态）。
    """
    last_sig = None
    while True:
        await asyncio.sleep(3)
        try:
            instances = list_game_instances()
            sig = instances_signature(instances)
            if sig == last_sig:
                continue
            last_sig = sig
            binding = HANDLE_OBJ.get_binding_info()
            if (not binding.get("alive")) and not task_manager.has_active():
                if instances:
                    HANDLE_OBJ.auto_bind()
                else:
                    HANDLE_OBJ.unbind()
                binding = HANDLE_OBJ.get_binding_info()
            _notify(
                "event.game_instances_changed",
                {
                    "instances": [_enrich_instance(it) for it in instances],
                    "binding": _enrich_binding(binding),
                    "mode": suggest_bind_mode(instances),
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"游戏实例监视器错误: {exc}")


async def _serve() -> None:
    host = RPC_CONFIG["host"]
    port = RPC_CONFIG["port"]
    logger.info(f"最小 RPC 服务监听 ws://{host}:{port}（仅 handle.* + 实例推送）")
    asyncio.create_task(_game_instance_watcher())
    async with websockets.serve(_ws_handler, host, port, max_size=10 * 1024 * 1024):
        await asyncio.Future()


def main() -> None:
    try:
        asyncio.run(_serve())
    except KeyboardInterrupt:
        logger.info("最小 RPC 服务已停止")


if __name__ == "__main__":
    main()
