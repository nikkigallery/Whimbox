"""RPC 层共享常量。

仅放无依赖的定义，避免引入重型模块（如 rpc_method_groups 会拖入 cv2 等），
方便下游方法组与测试轻量导入。
"""
from __future__ import annotations

# 哨兵：表示方法未被本组处理，分派链应继续向下传递。
UNHANDLED = object()
