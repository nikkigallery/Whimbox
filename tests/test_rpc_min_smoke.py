#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""run_rpc_min 真实端口冒烟：绑定 8350、复刻官方 serve 调用方式，验证 handle.* 协议。"""
import asyncio
import json
import sys

sys.path.insert(0, r"I:/Projects/Whimbox")

import websockets

import run_rpc_min as m


async def main() -> None:
    # 用与 run_rpc_min._serve 完全一致的方式起服务（绑定真实 8350，验证 handler 签名兼容）
    server = await websockets.serve(m._ws_handler, "127.0.0.1", 8350, max_size=10 * 1024 * 1024)
    try:
        async with websockets.connect("ws://127.0.0.1:8350") as ws:
            # 1) list_instances
            await ws.send(
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "handle.list_instances", "params": {}})
            )
            resp = json.loads(await ws.recv())
            assert resp.get("id") == 1 and "result" in resp, resp
            print("handle.list_instances OK ->", resp["result"])

            # 2) get_binding
            await ws.send(
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "handle.get_binding", "params": {}})
            )
            resp = json.loads(await ws.recv())
            assert resp.get("id") == 2 and "result" in resp, resp
            print("handle.get_binding OK ->", resp["result"])

            # 3) 未知方法 -> -32601 (minimal mode)
            await ws.send(
                json.dumps({"jsonrpc": "2.0", "id": 3, "method": "agent.chat", "params": {}})
            )
            resp = json.loads(await ws.recv())
            assert resp.get("id") == 3 and resp.get("error", {}).get("code") == -32601, resp
            print("未知方法 -> -32601 OK")

            # 4) 参数错误的 handle 方法 -> -32000
            await ws.send(
                json.dumps({"jsonrpc": "2.0", "id": 4, "method": "handle.bind_instance", "params": {}})
            )
            resp = json.loads(await ws.recv())
            assert resp.get("id") == 4 and resp.get("error", {}).get("code") == -32000, resp
            print("handle.bind_instance 缺 pid -> -32000 OK")
    finally:
        server.close()
        await server.wait_closed()
    print("SMOKE PASS")


if __name__ == "__main__":
    asyncio.run(main())
