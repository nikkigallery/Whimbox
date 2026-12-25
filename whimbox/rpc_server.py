import asyncio
import json
import time
from typing import Any, Dict, Optional, Set

import websockets
from pynput import keyboard

from whimbox.common.cvars import RPC_CONFIG, has_foreground_task, toggle_task_pause
from whimbox.common.logger import logger
from whimbox.common.notification import send_notification
from whimbox.common.scripts_watcher import scripts_watcher
from whimbox.config.config import global_config
from whimbox.event_bus import set_notifier
from whimbox.plugin_runtime import get_registry, init_plugins, get_loaded_plugins, get_plugins_version
from whimbox.rpc_method_groups import (
    UNHANDLED,
    handle_background_method,
    handle_config_method,
    handle_map_mask_method,
    handle_redeem_codes_method,
    handle_script_method,
)
from whimbox.session_manager import session_manager
from whimbox.task_manager import task_manager


_clients: Set[Any] = set()
_client_send_locks: Dict[Any, asyncio.Lock] = {}
_loop: Optional[asyncio.AbstractEventLoop] = None
_overlay_hotkey_listener: Optional[keyboard.Listener] = None
_last_overlay_hotkey_ts = 0.0
_last_pause_hotkey_ts = 0.0
_pause_hotkey_down = False
_task_stopping_run_ids: Set[str] = set()
_one_dragon_auto_start_scheduled = False


async def _broadcast(method: str, params: Dict[str, Any]) -> None:
    if not _clients:
        return
    payload = {"jsonrpc": "2.0", "method": method, "params": params}
    message = json.dumps(payload, ensure_ascii=False)
    stale = []
    for client in _clients:
        try:
            lock = _client_send_locks.get(client)
            if lock is None:
                await client.send(message)
            else:
                async with lock:
                    await client.send(message)
        except Exception:  # noqa: BLE001
            stale.append(client)
    for client in stale:
        _clients.discard(client)
        _client_send_locks.pop(client, None)


def _notify(method: str, params: Dict[str, Any]) -> None:
    global _loop
    if _loop is None:
        try:
            _loop = asyncio.get_running_loop()
        except RuntimeError:
            return

    if _loop.is_running():
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        if running_loop is not None and _loop == running_loop:
            asyncio.create_task(_broadcast(method, params))
        else:
            asyncio.run_coroutine_threadsafe(_broadcast(method, params), _loop)


def notify_event(method: str, params: Dict[str, Any]) -> None:
    _notify(method, params)


def _notify_run_status(
    *,
    session_id: str,
    run_id: str,
    source: str,
    phase: str,
    tool_id: str = "",
    detail: str = "",
    tool_call_id: str = "",
    result: Optional[Dict[str, Any]] = None,
    error: str = "",
    ui_behavior: str = "",
) -> None:
    payload: Dict[str, Any] = {
        "session_id": session_id or "default",
        "run_id": run_id or "",
        "source": source,
        "phase": phase,
    }
    if source == "task" and run_id:
        payload["task_id"] = run_id
    if tool_id:
        payload["tool_id"] = tool_id
    if detail:
        payload["detail"] = detail
    if tool_call_id:
        payload["tool_call_id"] = tool_call_id
    if result is not None:
        payload["result"] = result
    if error:
        payload["error"] = error
    if ui_behavior:
        payload["ui_behavior"] = ui_behavior
    _notify("event.run.status", payload)


def _notify_run_log(
    *,
    session_id: str,
    run_id: str,
    source: str,
    message: str,
    raw_message: str,
    tool_call_id: str = "",
    level: str = "info",
    type_: str = "update_ai_message",
) -> None:
    payload: Dict[str, Any] = {
        "session_id": session_id or "default",
        "run_id": run_id or "",
        "source": source,
        "message": message,
        "raw_message": raw_message,
        "level": level,
        "type": type_,
    }
    if tool_call_id:
        payload["tool_call_id"] = tool_call_id
    _notify("event.run.log", payload)


def _emit_task_stopping(task_info: Dict[str, Any], *, detail: str = "manual_stop") -> None:
    run_id = str(task_info.get("task_id") or "")
    if run_id and run_id in _task_stopping_run_ids:
        return
    if run_id:
        _task_stopping_run_ids.add(run_id)
    session_id = str(task_info.get("session_id") or "default")
    tool_id = str(task_info.get("tool_id") or "")
    tool_meta = get_registry().get_tool_metadata(tool_id)
    _notify_run_status(
        session_id=session_id,
        run_id=run_id,
        source="task",
        phase="stopping",
        tool_id=tool_id,
        detail=detail,
        ui_behavior=str(tool_meta.get("ui_behavior") or "silent"),
    )
    _notify_run_log(
        session_id=session_id,
        run_id=run_id,
        source="task",
        message="⏳ 停止任务中，请稍等...",
        raw_message="停止任务中，请稍等...",
    )


def _request_global_stop(*, detail: str) -> bool:
    stopped_any = False

    for task_info in task_manager.stop_all():
        _emit_task_stopping(task_info, detail=detail)
        stopped_any = True

    return stopped_any


def _get_stop_hotkey() -> str:
    try:
        key = global_config.get("Whimbox", "stop_key")
        if isinstance(key, str) and key.strip():
            return key.strip()
    except Exception:
        pass
    return "/"


def _get_pause_hotkey() -> str:
    try:
        key = global_config.get("Whimbox", "pause_key")
        if isinstance(key, str) and key.strip():
            return key.strip()
    except Exception:
        pass
    return "]"


def _is_hotkey_match(key: keyboard.Key | keyboard.KeyCode, configured: str) -> bool:
    if not configured:
        return False
    configured = configured.strip()
    if not configured:
        return False
    if len(configured) == 1:
        return hasattr(key, "char") and key.char == configured
    try:
        return key == getattr(keyboard.Key, configured)
    except AttributeError:
        return False


def _start_overlay_hotkey_listener() -> None:
    global _overlay_hotkey_listener, _last_overlay_hotkey_ts
    if _overlay_hotkey_listener is not None:
        return

    def on_press(key):
        global _last_overlay_hotkey_ts, _last_pause_hotkey_ts, _pause_hotkey_down
        try:
            configured = _get_stop_hotkey()
            pause_key = _get_pause_hotkey()
            if (
                configured != pause_key
                and _is_hotkey_match(key, pause_key)
                and has_foreground_task()
            ):
                if _pause_hotkey_down:
                    return
                _pause_hotkey_down = True
                now = time.monotonic()
                if now - _last_pause_hotkey_ts < 0.25:
                    return
                _last_pause_hotkey_ts = now
                paused = toggle_task_pause()
                if paused:
                    from whimbox.interaction.interaction_core import itt

                    itt.release_held_inputs()
                message = f"任务已暂停，按 {pause_key} 继续" if paused else "任务已继续"
                logger.info(message)
                for task_info in task_manager.get_active():
                    _notify_run_log(
                        session_id=task_info["session_id"],
                        run_id=task_info["task_id"],
                        source="task",
                        message=message,
                        raw_message=message,
                    )
                return
            if not _is_hotkey_match(key, configured):
                return

            now = time.monotonic()
            if now - _last_overlay_hotkey_ts < 0.2:
                return
            _last_overlay_hotkey_ts = now

            if has_foreground_task():
                _request_global_stop(detail="hotkey_stop")

        except Exception as exc:  # noqa: BLE001
            logger.debug(f"overlay hotkey listener error: {exc}")

    def on_release(key):
        global _pause_hotkey_down
        pause_key = _get_pause_hotkey()
        if _is_hotkey_match(key, pause_key) or (pause_key == ">" and _is_hotkey_match(key, ".")):
            _pause_hotkey_down = False

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.daemon = True
    listener.start()
    _overlay_hotkey_listener = listener
    logger.info("Overlay global hotkey listener started")


def _record_path_run_if_needed(
    tool_id: str,
    input_data: Dict[str, Any],
    *,
    status: str,
    message: str,
) -> None:
    if tool_id != "nikki.load_path":
        return
    try:
        from whimbox import dashboard

        path_name = str(input_data.get("path_name") or "").strip() or "未命名路线"
        dashboard.record_path_run(path_name, status, message)
        _notify("event.dashboard.changed", {})
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"failed to record path run to dashboard: {exc}")


async def _run_registered_task(
    task: Any,
    *,
    session_id: str,
    tool_id: str,
    input_data: Dict[str, Any],
) -> None:
    registry = get_registry()
    tool_meta = registry.get_tool_metadata(tool_id)
    ui_behavior = str(tool_meta.get("ui_behavior") or "silent")
    finish_actions = {}
    task_manager.set_state(task.task_id, "RUNNING")
    _task_stopping_run_ids.discard(task.task_id)
    _notify_run_status(
        session_id=session_id,
        run_id=task.task_id,
        source="task",
        phase="started",
        tool_id=tool_id,
        ui_behavior=ui_behavior,
    )
    try:
        wait_status_sent = False

        def _emit_waiting() -> None:
            nonlocal wait_status_sent
            if wait_status_sent:
                return
            wait_status_sent = True
            _notify_run_status(
                session_id=session_id,
                run_id=task.task_id,
                source="task",
                phase="running",
                tool_id=tool_id,
                detail="waiting_for_lock",
                ui_behavior=ui_behavior,
            )

        result = await asyncio.to_thread(
            registry.invoke,
            tool_id,
            session_id,
            input_data,
            {
                "session_id": session_id,
                "stop_event": task.stop_event,
                "run_id": task.task_id,
                "invocation_source": "task",
                "wait_policy": "wait",
                "on_wait": _emit_waiting,
                "defer_finish_actions": finish_actions.update,
            },
        )
        result_status = ""
        if isinstance(result, dict):
            result_status = str(result.get("status") or "").lower()

        if result_status == "stop":
            task_manager.set_state(task.task_id, "CANCELLED", result=result)
            _notify_run_status(
                session_id=session_id,
                run_id=task.task_id,
                source="task",
                phase="cancelled",
                tool_id=tool_id,
                result=result,
                ui_behavior=ui_behavior,
            )
            msg = str((result or {}).get("message") or "任务已停止")
            _record_path_run_if_needed(tool_id, input_data, status="stopped", message=msg)
            _notify(
                "event.run.log",
                {
                    "session_id": session_id,
                    "run_id": task.task_id,
                    "source": "task",
                    "message": f"🛑 任务已停止：{msg}",
                    "raw_message": msg,
                    "level": "info",
                    "type": "finalize_ai_message",
                },
            )
        elif result_status in {"error", "failed", "busy"}:
            error_msg = str((result or {}).get("message") or "Task failed")
            task_manager.set_state(task.task_id, "ERROR", error=error_msg, result=result)
            _record_path_run_if_needed(tool_id, input_data, status="failed", message=error_msg)
            _notify_run_status(
                session_id=session_id,
                run_id=task.task_id,
                source="task",
                phase="error",
                tool_id=tool_id,
                result=result,
                error=error_msg,
                ui_behavior=ui_behavior,
            )
            _notify(
                "event.run.log",
                {
                    "session_id": session_id,
                    "run_id": task.task_id,
                    "source": "task",
                    "message": f"❌ 任务失败：{error_msg}",
                    "raw_message": error_msg,
                    "level": "error",
                    "type": "finalize_ai_message",
                },
            )
        else:
            task_manager.set_state(task.task_id, "SUCCESS", result=result)
            msg = str((result or {}).get("message") or "任务已完成")
            _record_path_run_if_needed(tool_id, input_data, status="success", message=msg)
            _notify_run_status(
                session_id=session_id,
                run_id=task.task_id,
                source="task",
                phase="completed",
                tool_id=tool_id,
                result=result,
                ui_behavior=ui_behavior,
            )
            _notify(
                "event.run.log",
                {
                    "session_id": session_id,
                    "run_id": task.task_id,
                    "source": "task",
                    "message": f"✅ 任务已完成：{msg}",
                    "raw_message": msg,
                    "level": "info",
                    "type": "finalize_ai_message",
                },
            )
    except asyncio.CancelledError:
        cancelled_result = {"status": "stop", "message": "手动停止"}
        task_manager.set_state(task.task_id, "CANCELLED", result=cancelled_result)
        _record_path_run_if_needed(tool_id, input_data, status="stopped", message="手动停止")
        _notify_run_status(
            session_id=session_id,
            run_id=task.task_id,
            source="task",
            phase="cancelled",
            tool_id=tool_id,
            result=cancelled_result,
            ui_behavior=ui_behavior,
        )
        _notify(
            "event.run.log",
            {
                "session_id": session_id,
                "run_id": task.task_id,
                "source": "task",
                "message": "🛑 任务已停止：手动停止",
                "raw_message": "手动停止",
                "level": "info",
                "type": "finalize_ai_message",
            },
        )
    except Exception as exc:  # noqa: BLE001
        import traceback
        logger.error(traceback.format_exc())
        task_manager.set_state(task.task_id, "ERROR", error=str(exc))
        _record_path_run_if_needed(tool_id, input_data, status="failed", message=str(exc))
        _notify_run_status(
            session_id=session_id,
            run_id=task.task_id,
            source="task",
            phase="error",
            tool_id=tool_id,
            error=str(exc),
            ui_behavior=ui_behavior,
        )
        _notify(
            "event.run.log",
            {
                "session_id": session_id,
                "run_id": task.task_id,
                "source": "task",
                "message": f"❌ 任务失败：{exc}",
                "raw_message": str(exc),
                "level": "error",
                "type": "finalize_ai_message",
            },
        )
        _notify(
            "event.error",
            {
                "session_id": session_id,
                "code": 1201,
                "message": "Task failed",
                "detail": {"task_id": task.task_id, "error": str(exc)},
            },
        )
    finally:
        stopped = task.stop_event.is_set() or task.task_id in _task_stopping_run_ids
        try:
            if not stopped and ui_behavior == "game_overlay" and task.state in {"SUCCESS", "ERROR"}:
                name = input_data.get("path_name") or input_data.get("macro_name") or tool_meta.get("name") or tool_id
                outcome = "任务完成" if task.state == "SUCCESS" else "任务失败"
                body = task.error or (task.result or {}).get("message") or name
                # When quitting/shutting down, don't leave delivery to a daemon thread.
                await asyncio.to_thread(send_notification, f"奇想盒 - {outcome}：{name}", str(body).strip() or name,
                                        threaded=not bool(finish_actions))
        except Exception as exc:
            logger.warning(f"发送任务结果通知失败：{exc}")
        if finish_actions and task.state == "SUCCESS" and not stopped:
            _notify("event.app.finish_actions", finish_actions)
        _task_stopping_run_ids.discard(task.task_id)
        idle_state = session_manager.set_state(session_id, "IDLE")
        if idle_state:
            _notify("event.session.state", idle_state)


def _start_registered_task(
    *,
    session_id: str,
    tool_id: str,
    input_data: Optional[Dict[str, Any]] = None,
    require_session: bool = True,
) -> Dict[str, Any]:
    resolved_session_id = str(session_id or "default")
    resolved_input = input_data or {}

    if require_session and not session_manager.get(resolved_session_id):
        raise ValueError("session not found")

    task = task_manager.create(session_id=resolved_session_id, tool_id=tool_id)
    session_state = session_manager.set_state(resolved_session_id, "RUNNING")
    if session_state:
        _notify("event.session.state", session_state)

    asyncio_task = asyncio.create_task(
        _run_registered_task(
            task,
            session_id=resolved_session_id,
            tool_id=tool_id,
            input_data=resolved_input,
        )
    )
    task_manager.attach_asyncio_task(task.task_id, asyncio_task)
    return {"task_id": task.task_id}


def _auto_start_one_dragon(session_id: str) -> None:
    global _one_dragon_auto_start_scheduled

    if _one_dragon_auto_start_scheduled:
        return
    if not global_config.get_bool("OneDragon", "auto_start", False):
        return

    _one_dragon_auto_start_scheduled = True

    try:
        result = _start_registered_task(
            session_id=session_id,
            tool_id="nikki.all_in_one",
            input_data={},
            require_session=True,
        )
        logger.info(
            f"已根据 OneDragon.auto_start 自动启动一条龙任务: {result['task_id']} (session_id={session_id})"
        )
    except Exception as exc:  # noqa: BLE001
        _one_dragon_auto_start_scheduled = False
        logger.exception(f"自动启动一条龙任务失败: {exc}")


def _result_response(request_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error_response(
    request_id: Any,
    code: int,
    message: str,
    data: Optional[Any] = None,
) -> Dict[str, Any]:
    payload = {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
    if data is not None:
        payload["error"]["data"] = data
    return payload


async def _dispatch(method: str, params: Dict[str, Any]) -> Any:
    if method == "dashboard.get":
        from whimbox.dashboard import overview
        data = await asyncio.to_thread(overview)
        return {**data, "busy": task_manager.has_active() or has_foreground_task()}
    if method in ("dashboard.sparkles", "dashboard.logout"):
        from whimbox.dashboard import sparkle_details, forget_role
        return await asyncio.to_thread(sparkle_details if method == "dashboard.sparkles" else forget_role, str(params.get("uid", "")))
    if method in ("dashboard.sync", "dashboard.sync_oversea"):
        from whimbox.dashboard import sync_journal
        try:
            return await asyncio.to_thread(sync_journal, params.get("momo_token"), params.get("momo_nid"), params.get("expected_uid"),
                                           "oversea" if method == "dashboard.sync_oversea" else "cn")
        except ValueError:
            raise
        except Exception:
            # Do not pass credentials through the generic RPC traceback logger.
            raise ValueError("手账同步失败，请确认登录及游戏同步状态后重试") from None

    if method == "session.create":
        name = params.get("name", "")
        profile = params.get("profile", "default")
        metadata = params.get("metadata", {}) or {}
        normalized_name = name or "default"
        normalized_profile = profile or "default"

        if normalized_name == "default" and normalized_profile == "default":
            existing_session = session_manager.find_default_session()
            if existing_session:
                _notify("event.session.state", existing_session)
                existing_session_id = str(existing_session.get("session_id") or "")
                _auto_start_one_dragon(existing_session_id)
                return {"session_id": existing_session_id}

        session = session_manager.create(
            name=name,
            profile=profile,
            metadata=metadata,
        )
        _notify("event.session.state", session_manager.get(session.session_id) or {})
        _auto_start_one_dragon(session.session_id)
        return {"session_id": session.session_id}

    if method == "session.list":
        return session_manager.list()

    if method == "session.get":
        session_id = params.get("session_id")
        if not session_id:
            raise ValueError("session_id is required")
        session = session_manager.get(session_id)
        if not session:
            raise ValueError("session not found")
        return session

    if method == "session.attach_window":
        session_id = params.get("session_id")
        window_handle = params.get("window_handle")
        if not session_id:
            raise ValueError("session_id is required")
        if window_handle is None:
            raise ValueError("window_handle is required")
        if not isinstance(window_handle, int):
            raise ValueError("window_handle must be integer")
        session = session_manager.update_window(session_id, window_handle)
        if not session:
            raise ValueError("session not found")
        _notify("event.session.state", session)
        return {"ok": True}

    if method == "session.close":
        session_id = params.get("session_id")
        if not session_id:
            raise ValueError("session_id is required")
        session = session_manager.get(session_id)
        ok = session_manager.close(session_id)
        if not ok:
            raise ValueError("session not found")
        if session:
            session["state"] = "CLOSED"
            _notify("event.session.state", session)
        return {"ok": True}

    if method == "task.run":
        session_id = params.get("session_id")
        tool_id = params.get("tool_id")
        input_data = params.get("input", {}) or {}
        if not session_id:
            raise ValueError("session_id is required")
        if not tool_id:
            raise ValueError("tool_id is required")
        if tool_id == "nikki.all_in_one" and (task_manager.has_active() or has_foreground_task()):
            raise ValueError("请先结束当前任务，再启动一条龙")
        return _start_registered_task(
            session_id=session_id,
            tool_id=tool_id,
            input_data=input_data,
            require_session=True,
        )

    if method == "task.stop":
        task_id = params.get("task_id")
        if not task_id:
            raise ValueError("task_id is required")
        task_info = task_manager.get(task_id)
        ok = task_manager.stop(task_id)
        if not ok:
            raise ValueError("task not found")
        _emit_task_stopping(task_info or {"task_id": task_id}, detail="manual_stop")
        return {"ok": True}

    if method == "health":
        return {"status": "ok"}

    if method == "plugin.reload":
        init_plugins(force_reload=True)
        return {
            "version": get_plugins_version(),
            "plugins": get_loaded_plugins(),
        }

    if method == "plugin.list":
        return {
            "version": get_plugins_version(),
            "plugins": get_loaded_plugins(),
        }

    result = handle_script_method(method, params)
    if result is not UNHANDLED:
        return result

    result = handle_config_method(method, params)
    if result is not UNHANDLED:
        return result

    result = handle_background_method(method, params)
    if result is not UNHANDLED:
        return result

    if method == "map_mask.get_point_detail":
        point_id = params.get("point_id")
        if not isinstance(point_id, str) or not point_id:
            raise ValueError("point_id is required")
        from whimbox.map.mask.service import map_mask_service

        return await asyncio.to_thread(map_mask_service.get_point_detail, point_id)

    result = handle_map_mask_method(method, params)
    if result is not UNHANDLED:
        return result

    if method.startswith("redeem_codes."):
        return await asyncio.to_thread(handle_redeem_codes_method, method, params)

    raise NotImplementedError(f"method not found: {method}")


async def _handle_message(message: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(message)
    except json.JSONDecodeError:
        return _error_response(None, -32700, "Parse error")

    if not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
        return _error_response(data.get("id") if isinstance(data, dict) else None, -32600, "Invalid Request")

    request_id = data.get("id")
    method = data.get("method")
    params = data.get("params") or {}

    if not method:
        return _error_response(request_id, -32600, "Invalid Request")

    # notification (no response)
    if request_id is None:
        try:
            await _dispatch(method, params if isinstance(params, dict) else {})
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"RPC notification error: {exc}")
        return None

    try:
        if params is not None and not isinstance(params, dict):
            return _error_response(request_id, -32602, "Invalid params")
        result = await _dispatch(method, params if isinstance(params, dict) else {})
        return _result_response(request_id, result)
    except ValueError as exc:
        data = {"detail": str(exc)}
        if reason := getattr(exc, "rpc_reason", None):
            data["reason"] = reason
        return _error_response(request_id, -32602, "Invalid params", data)
    except NotImplementedError as exc:
        return _error_response(request_id, -32601, "Method not found", {"detail": str(exc)})
    except Exception as exc:  # noqa: BLE001
        logger.exception("RPC internal error")
        return _error_response(request_id, -32603, "Internal error", {"detail": str(exc)})


async def _ws_handler(websocket):
    async def _process_and_reply(message: str) -> None:
        response = await _handle_message(message)
        if response is not None:
            lock = _client_send_locks.get(websocket)
            if lock is None:
                await websocket.send(json.dumps(response, ensure_ascii=False))
            else:
                async with lock:
                    await websocket.send(json.dumps(response, ensure_ascii=False))

    _clients.add(websocket)
    _client_send_locks[websocket] = asyncio.Lock()
    pending_tasks: Set[asyncio.Task] = set()
    try:
        async for message in websocket:
            task = asyncio.create_task(_process_and_reply(message))
            pending_tasks.add(task)
            task.add_done_callback(pending_tasks.discard)
    finally:
        for task in list(pending_tasks):
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
        _clients.discard(websocket)
        _client_send_locks.pop(websocket, None)


async def start_rpc_server():
    host = RPC_CONFIG["host"]
    port = RPC_CONFIG["port"]
    logger.info(f"RPC server listening on ws://{host}:{port}")
    global _loop
    _loop = asyncio.get_running_loop()
    set_notifier(notify_event)
    _start_overlay_hotkey_listener()
    scripts_watcher.start()
    try:
        async with websockets.serve(_ws_handler, host, port, max_size=10 * 1024 * 1024):
            await asyncio.Future()
    finally:
        scripts_watcher.stop()
