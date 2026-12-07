from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from whimbox.plugin_runtime import get_registry
from whimbox.session_manager import session_manager
from whimbox.task_manager import task_manager


STOP_KEYWORDS = ("停止", "结束", "停止任务", "结束任务", "stop")
DEFAULT_SESSION_ID = "default"


class ChannelReplyHandle:
    async def send_text(self, text: str) -> None:
        raise NotImplementedError

    async def send_tool_start(self, tool_name: str) -> None:
        raise NotImplementedError

    async def send_error(self, message: str) -> None:
        raise NotImplementedError


@dataclass(slots=True)
class ChannelInboundMessage:
    channel: str
    sender_id: str
    text: str
    reply: ChannelReplyHandle
    session_id: str = DEFAULT_SESSION_ID
    sender_name: str = ""
    attachments: list[dict[str, Any]] = field(default_factory=list)


def resolve_channel_session_id(session_id: str | None = None) -> str:
    candidate = str(session_id or "").strip()
    if candidate and candidate != DEFAULT_SESSION_ID:
        return candidate

    existing_session = session_manager.find_default_session()
    existing_session_id = str((existing_session or {}).get("session_id") or "").strip()
    if existing_session_id:
        return existing_session_id

    created_session = session_manager.create(name="default", profile="default")
    return created_session.session_id


def is_session_busy(session_id: str) -> bool:
    return task_manager.has_active(session_id)


def _resolve_tool_display_name(tool_id: str) -> str:
    resolved_tool_id = str(tool_id or "").strip()
    if not resolved_tool_id:
        return ""
    try:
        registry = get_registry()
        for item in registry.list_tools():
            if str(item.get("tool_id") or "").strip() == resolved_tool_id:
                return str(item.get("name") or resolved_tool_id).strip()
    except Exception:
        pass
    return resolved_tool_id


def describe_session_activity(session_id: str) -> str:
    active_tasks = task_manager.get_active_for_session(session_id)
    if active_tasks:
        tool_id = str(active_tasks[0].get("tool_id") or "").strip()
        task_name = _resolve_tool_display_name(tool_id)
        if task_name:
            return f"当前已有任务在运行：{task_name}。请先发送“停止”或等待任务结束。"
        return "当前已有任务在运行，请先发送“停止”或等待任务结束。"

    return "当前正在处理上一条消息。请先发送“停止”或等待任务结束。"


def stop_session_work(session_id: str) -> dict[str, Any]:
    stopped_tasks = task_manager.stop_active_for_session(session_id)
    stopped_any = bool(stopped_tasks)
    return {
        "stopped": stopped_any,
        "tool_running": False,
        "task_count": len(stopped_tasks),
    }


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().split())


def _is_stop_command(text: str) -> bool:
    normalized = _normalize_text(text).lower()
    if not normalized:
        return False
    return any(keyword in normalized for keyword in STOP_KEYWORDS)


async def handle_inbound_message(message: ChannelInboundMessage) -> None:
    session_id = resolve_channel_session_id(message.session_id)
    message.session_id = session_id
    text = _normalize_text(message.text)
    if not text:
        await message.reply.send_error("暂不支持该消息类型，请发送文本指令。")
        return


    if _is_stop_command(text):
        stop_result = stop_session_work(session_id)
        if stop_result["stopped"]:
            await message.reply.send_text("已收到停止指令，正在结束当前任务。")
        else:
            await message.reply.send_text("当前没有运行中的任务。")
        return

    if is_session_busy(session_id):
        await message.reply.send_text(describe_session_activity(session_id))
        return

    await message.reply.send_text("内置 AI 对话已移除。请在奇想盒中启动任务，或发送“停止”结束当前任务。")
