from __future__ import annotations

import json
import os
import time
from typing import Any, Dict

from whimbox.common.custom_flow import get_custom_flow_state, save_custom_flow_state
from whimbox.common.energy_allocation import (
    DEFAULT_ITEMS, default_level_options, energy_options, material_cost_options,
    normalize_energy_items, normalize_material_cost, realm_preferences,
)
from whimbox.common.path_lib import ASSETS_PATH
from whimbox.common.scripts_manager import scripts_manager
from whimbox.config.config import global_config
from whimbox.config.default_config import DEFAULT_CONFIG
from whimbox.event_bus import emit_event
from whimbox.task.background_task import BackgroundFeature, background_manager


UNHANDLED = object()

_setting_options_cache: Dict[str, Any] | None = None
_last_map_mask_window_refresh = 0.0


def handle_script_method(method: str, params: Dict[str, Any]) -> Any:
    if method == "script.query_path":
        name = params.get("name")
        target = params.get("target")
        nav_type = params.get("type")
        count = params.get("count")
        show_default = bool(params.get("show_default", False))
        if isinstance(count, str):
            try:
                count = int(count)
            except ValueError as exc:
                raise ValueError("count must be a number") from exc
        paths = scripts_manager.query_path(
            name=name,
            target=target,
            type=nav_type,
            count=count,
            return_one=False,
            show_default=show_default,
        )
        return [
            {
                "info": _serialize_script_info(record),
                "loops": [loop.model_dump() for loop in record.loops],
                "source": scripts_manager.get_script_source(record.info.name, is_macro=False),
            }
            for record in paths
        ]

    if method == "script.query_macro":
        name = params.get("name")
        is_play_music = bool(params.get("is_play_music", False))
        show_default = bool(params.get("show_default", False))
        macros = scripts_manager.query_macro(
            name=name,
            is_play_music=is_play_music,
            return_one=False,
            show_default=show_default,
        )
        return [
            {
                "info": _serialize_script_info(record),
                "source": scripts_manager.get_script_source(record.info.name, is_macro=True),
            }
            for record in macros
        ]

    if method == "script.delete":
        name = params.get("name")
        category = params.get("category")
        if not name:
            raise ValueError("name is required")
        if category not in ("path", "macro", "music"):
            raise ValueError("category must be one of: path, macro, music")
        if category == "path":
            deleted = scripts_manager.delete_path(name)
        else:
            deleted = scripts_manager.delete_macro(name)
        return {"deleted": deleted}

    if method == "script.get":
        name = params.get("name")
        category = params.get("category")
        if not name:
            raise ValueError("name is required")
        if category not in ("path", "macro", "music"):
            raise ValueError("category must be one of: path, macro, music")
        result = scripts_manager.get_script(str(name), str(category))
        if result is None:
            raise ValueError(f"脚本不存在: {name}")
        return result

    if method == "script.save":
        category = params.get("category")
        data = params.get("data")
        original_name = params.get("original_name")
        overwrite = _coerce_bool(params.get("overwrite", False))
        if category not in ("path", "macro", "music"):
            raise ValueError("category must be one of: path, macro, music")
        if not isinstance(data, dict):
            raise ValueError("data must be an object")
        if category == "path":
            result = scripts_manager.save_path(
                data,
                original_name=str(original_name) if original_name else None,
                overwrite=overwrite,
            )
        else:
            result = scripts_manager.save_macro(
                data,
                original_name=str(original_name) if original_name else None,
                overwrite=overwrite,
            )
        emit_event(
            "event.scripts.changed",
            {
                "path_count": result.get("path_count", 0),
                "macro_count": result.get("macro_count", 0),
                "music_count": result.get("music_count", 0),
                "source": "editor",
            },
        )
        return result

    if method == "script.editor_meta":
        from whimbox.common.game_keybinds import GAME_KEYBIND_ATTRIBUTES

        keybinds_cfg = DEFAULT_CONFIG.get("Keybinds") or {}
        game_keys = [
            {
                "value": key_id,
                "label": str((keybinds_cfg.get(key_id) or {}).get("description") or key_id),
            }
            for key_id in GAME_KEYBIND_ATTRIBUTES
        ]
        return {"game_keys": game_keys}

    if method == "script.refresh":
        snapshot = scripts_manager.init_scripts_dict()
        emit_event("event.scripts.changed", {**snapshot, "source": "manual"})
        return {"ok": True, **snapshot}

    return UNHANDLED


def handle_config_method(method: str, params: Dict[str, Any]) -> Any:
    if method == "one_dragon.energy.get":
        raw = global_config.get("OneDragonEnergyAllocation", "items", DEFAULT_ITEMS)
        try:
            items = normalize_energy_items(raw)
        except ValueError:
            items = normalize_energy_items(DEFAULT_ITEMS)
        options = energy_options()
        return {
            **realm_preferences(global_config),
            "items": items,
            "options": {
                **options,
                "default_monster": default_level_options("monster", options),
                "default_bless": default_level_options("bless", options),
                "material_cost": material_cost_options(),
            },
        }

    if method == "one_dragon.energy.update":
        if not {"items", "material_cost", "default_monster", "default_bless", "double_priority"}.intersection(params):
            raise ValueError("没有要保存的体力分配配置")
        items = normalize_energy_items(params["items"]) if "items" in params else None
        material_cost = normalize_material_cost(params["material_cost"]) if "material_cost" in params else None
        updates = {}
        if "double_priority" in params:
            if type(params["double_priority"]) is not bool:
                raise ValueError("双倍活动优先必须是布尔值")
            updates["double_priority"] = str(params["double_priority"]).lower()
        options = energy_options()
        for kind in ("bless", "monster"):
            key = "default_" + kind
            if key in params:
                if not isinstance(params[key], str) or params[key] not in default_level_options(kind, options):
                    raise ValueError(f"不支持的默认关卡: {params[key]}")
                updates[key] = params[key]
        for key, value in updates.items():
            global_config.set("OneDragonEnergyAllocation", key, value)
        if items is not None:
            global_config.set("OneDragonEnergyAllocation", "items", items)
        if material_cost is not None:
            global_config.set("OneDragonEnergyAllocation", "material_cost", material_cost)
        if not global_config.save():
            raise ValueError("保存体力分配失败")
        return {"ok": True}

    if method == "config.get":
        path = params.get("path", "OneDragon")
        value = _get_config_value(path)
        return {"path": path, "value": value}

    if method == "config.meta":
        section = params.get("section", "OneDragon")
        if section not in DEFAULT_CONFIG:
            raise ValueError(f"config section not found: {section}")
        setting_options = _load_setting_options()
        items = []
        for key, item in DEFAULT_CONFIG.get(section, {}).items():
            value = item.get("value")
            meta_item = {
                "key": key,
                "description": item.get("description", ""),
                "type": _infer_config_type(value),
            }
            if key in setting_options:
                meta_item["options"] = setting_options.get(key, [])
            items.append(meta_item)
        return {"section": section, "items": items}

    if method == "config.update":
        updates = params.get("updates")
        if updates is not None:
            if not isinstance(updates, list):
                raise ValueError("updates must be a list")
            for item in updates:
                if not isinstance(item, dict):
                    raise ValueError("update item must be object")
                _apply_config_update(item.get("path"), item.get("value"))
        else:
            _apply_config_update(params.get("path"), params.get("value"))
        if not global_config.save():
            raise ValueError("config save failed")
        return {"ok": True}

    if method == "one_dragon.flow.get":
        pre_custom_steps = _get_one_dragon_pre_custom_steps()
        post_custom_steps = _get_one_dragon_post_custom_steps()
        return {
            "default_steps": _get_one_dragon_default_steps(),
            "pre_custom_steps": pre_custom_steps,
            "post_custom_steps": post_custom_steps,
            "custom_steps": post_custom_steps,
        }

    if method == "one_dragon.flow.update":
        _update_one_dragon_flow(
            default_steps=params.get("default_steps"),
            pre_custom_steps=params.get("pre_custom_steps"),
            post_custom_steps=params.get("post_custom_steps"),
        )
        pre_custom_steps = _get_one_dragon_pre_custom_steps()
        post_custom_steps = _get_one_dragon_post_custom_steps()
        return {
            "ok": True,
            "default_steps": _get_one_dragon_default_steps(),
            "pre_custom_steps": pre_custom_steps,
            "post_custom_steps": post_custom_steps,
            "custom_steps": post_custom_steps,
        }

    if method == "custom_flow.get":
        return get_custom_flow_state()

    if method == "custom_flow.update":
        state = save_custom_flow_state(
            params.get("flows"),
            params.get("active_flow_id"),
        )
        return {"ok": True, **state}

    return UNHANDLED


def handle_background_method(method: str, params: Dict[str, Any]) -> Any:
    if method == "background.get":
        return _get_background_state()

    if method == "background.set":
        updates = params.get("updates")
        if updates is not None:
            if not isinstance(updates, list):
                raise ValueError("updates must be a list")
            for item in updates:
                if not isinstance(item, dict):
                    raise ValueError("update item must be object")
                _set_background_feature(
                    item.get("feature"), bool(item.get("enabled"))
                )
        else:
            _set_background_feature(
                params.get("feature"), bool(params.get("enabled"))
            )
        return _get_background_state()

    return UNHANDLED


def handle_map_mask_method(method: str, params: Dict[str, Any]) -> Any:
    if not method.startswith("map_mask."):
        return UNHANDLED

    if method == "map_mask.get_game_window_state":
        global _last_map_mask_window_refresh
        from whimbox.common.handle_lib import HANDLE_OBJ

        now = time.monotonic()
        if HANDLE_OBJ.is_alive():
            HANDLE_OBJ.refresh_if_foreground_changed()
        elif now - _last_map_mask_window_refresh >= 0.25:
            HANDLE_OBJ.refresh_handle()
            _last_map_mask_window_refresh = now

        found = bool(HANDLE_OBJ.is_alive())
        physical_x, physical_y, physical_width, physical_height = (
            HANDLE_OBJ.get_window_rect() if found else (0, 0, 0, 0)
        )
        scale_factor = HANDLE_OBJ.get_window_scale_factor() if found else 1.0
        if scale_factor <= 0:
            scale_factor = 1.0
        return {
            "found": found,
            # Win32 returns this client-area rectangle in physical screen pixels.
            # Electron owns the physical-pixel -> DIP conversion because it knows
            # the target display layout and its own DPI-awareness context.
            "coordinateSpace": "physical",
            "x": physical_x,
            "y": physical_y,
            "width": physical_width,
            "height": physical_height,
            "dpi": round(scale_factor * 96),
            "dpiScale": scale_factor,
            "isForeground": HANDLE_OBJ.is_foreground() if found else False,
            "isMinimized": bool(HANDLE_OBJ.is_minimized()) if found else False,
        }

    from whimbox.map.mask.service import map_mask_service

    if method == "map_mask.get_labels":
        return {
            "labels": map_mask_service.get_labels(),
            "selected_label_ids": map_mask_service.get_selected_label_ids(),
        }

    if method == "map_mask.prepare_points":
        return map_mask_service.prepare_points()

    if method == "map_mask.set_enabled":
        enabled = params.get("enabled")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        return map_mask_service.set_enabled(enabled)

    if method == "map_mask.set_selected_labels":
        label_ids = params.get("selected_label_ids", params.get("label_ids", []))
        if not isinstance(label_ids, list):
            raise ValueError("selected_label_ids must be a list")
        return map_mask_service.set_selected_label_ids([str(item) for item in label_ids])

    if method == "map_mask.get_visible_points":
        return map_mask_service.get_visible_points(
            viewport=_parse_map_mask_viewport(params.get("viewport")),
            map_name=_parse_optional_string(params.get("map_name")),
            label_ids=_parse_optional_string_list(params.get("label_ids")),
        )

    if method == "map_mask.get_user_status":
        return map_mask_service.get_user_status()

    if method == "map_mask.set_pearpal_region":
        return map_mask_service.set_pearpal_region(
            _parse_optional_string(params.get("region")) or "cn"
        )

    if method == "map_mask.submit_pearpal_login":
        return map_mask_service.submit_pearpal_login(
            _parse_optional_string(params.get("region")) or "cn",
            params.get("momo_token"),
            params.get("momo_nid"),
            silent=_coerce_bool(params.get("silent", False)),
        )

    if method == "map_mask.refresh_pearpal_user_state":
        return map_mask_service.refresh_pearpal_user_state()

    if method == "map_mask.disconnect_pearpal_user":
        return map_mask_service.disconnect_pearpal_user()

    if method == "map_mask.clear_pearpal_login":
        return map_mask_service.clear_pearpal_login_information(
            _parse_optional_string(params.get("region")) or "cn"
        )

    if method == "map_mask.set_hide_awarded":
        return map_mask_service.set_hide_awarded(
            _coerce_bool(params.get("hide_awarded", True))
        )

    return UNHANDLED


def handle_redeem_codes_method(method: str, params: Dict[str, Any]) -> Any:
    if method == "redeem_codes.list":
        from whimbox.task.daily_task.redeem_codes_task import list_redeem_codes_view

        return list_redeem_codes_view(
            region=_parse_optional_string(params.get("region")) or "auto",
            account=_parse_optional_string(params.get("account")) or "",
            refresh=_coerce_bool(params.get("refresh", False)),
        )

    if method == "redeem_codes.set_claimed":
        from whimbox.dashboard import set_redeem_code_claimed

        account = _parse_optional_string(params.get("account"))
        code = _parse_optional_string(params.get("code"))
        if not account or not code:
            raise ValueError("account and code are required")
        claimed = _coerce_bool(params.get("claimed", True))
        ok = set_redeem_code_claimed(account, code, claimed)
        return {
            "ok": ok,
            "account": account,
            "code": code,
            "claimed": claimed,
            "status": "redeemed" if claimed else "pending",
        }

    return UNHANDLED


def _parse_map_mask_viewport(value: Any):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("viewport must be an object")
    from whimbox.map.mask.models import MapMaskViewport

    return MapMaskViewport.from_dict(value)


def _parse_optional_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_optional_string_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("label_ids must be a list")
    return [str(item) for item in value]


def _load_setting_options() -> Dict[str, Any]:
    global _setting_options_cache
    if _setting_options_cache is not None:
        return _setting_options_cache
    try:
        path = os.path.join(ASSETS_PATH, "setting_options.json")
        with open(path, "r", encoding="utf-8") as f:
            _setting_options_cache = json.load(f)
    except Exception:
        _setting_options_cache = {}
    return _setting_options_cache


def _infer_config_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, list):
        return "array"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        lowered = value.lower()
        if lowered in ("true", "false"):
            return "boolean"
        numeric = value.replace(".", "", 1).replace("-", "", 1)
        if numeric.isdigit():
            return "number"
    return "string"


def _serialize_script_info(record: Any) -> Dict[str, Any]:
    info = getattr(record, "info", None)
    if info is None:
        return {}
    try:
        return info.model_dump()
    except Exception:
        return {}


def _get_background_state() -> Dict[str, Any]:
    feature_keys = {feature.value for feature in BackgroundFeature}
    feature_items = [
        {
            "key": key,
            "label": item.get("description", key),
            "description": item.get("description", ""),
            "type": _infer_config_type(item.get("value")),
        }
        for key, item in (DEFAULT_CONFIG.get("BackgroundTask") or {}).items()
        if key in feature_keys
    ]
    return {
        "running": background_manager.is_running(),
        "features": {
            feature.value: background_manager.is_feature_enabled(feature)
            for feature in BackgroundFeature
        },
        "feature_items": feature_items,
    }


def _set_background_feature(feature_key: str, enabled: bool) -> None:
    try:
        feature = BackgroundFeature(feature_key)
    except ValueError as exc:
        raise ValueError(f"invalid feature: {feature_key}") from exc
    background_manager.set_feature_enabled(feature, enabled)
    any_enabled = any(
        background_manager.is_feature_enabled(item) for item in BackgroundFeature
    )
    if any_enabled and not background_manager.is_running():
        background_manager.start_background_task()
    elif not any_enabled and background_manager.is_running():
        background_manager.stop_background_task()


def _split_config_path(path: str) -> list[str]:
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path is required")
    return [part for part in path.split(".") if part]


def _get_config_value(path: str) -> Any:
    parts = _split_config_path(path)
    if len(parts) == 1:
        section = global_config.config.get(parts[0])
        if section is None:
            raise ValueError(f"config section not found: {parts[0]}")
        return section
    if len(parts) == 2:
        section = global_config.config.get(parts[0]) or {}
        if parts[1] not in section:
            raise ValueError(f"config key not found: {path}")
        return section.get(parts[1])
    raise ValueError("path must be in 'Section' or 'Section.key' format")


def _apply_config_update(path: str, value: Any) -> None:
    parts = _split_config_path(path)
    if len(parts) != 2:
        raise ValueError("update path must be in 'Section.key' format")
    section, key = parts
    global_config.set(section, key, value)


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


def _get_one_dragon_default_steps() -> list[Dict[str, Any]]:
    section = global_config.config.get("OneDragonDefaultSteps") or {}
    defaults = DEFAULT_CONFIG.get("OneDragonDefaultSteps") or {}
    items = []
    for key, default_item in defaults.items():
        item = section.get(key) or {}
        items.append(
            {
                "key": key,
                "label": str(
                    item.get("description")
                    or default_item.get("description")
                    or key
                ),
                "enabled": _coerce_bool(item.get("value", default_item.get("value"))),
            }
        )
    return items


def _normalize_one_dragon_custom_step(step: Any) -> Dict[str, Any]:
    if not isinstance(step, dict):
        raise ValueError("custom step must be an object")
    step_id = str(step.get("id") or "").strip()
    if not step_id:
        raise ValueError("custom step id is required")
    step_type = str(step.get("type") or "").strip()
    if step_type not in ("path", "macro"):
        raise ValueError("custom step type must be one of: path, macro")
    script_name = str(step.get("script_name") or "").strip()
    return {
        "id": step_id,
        "enabled": _coerce_bool(step.get("enabled", True)),
        "type": step_type,
        "script_name": script_name,
    }


def _get_one_dragon_custom_steps_from_section(section_name: str) -> list[Dict[str, Any]]:
    raw_items = []
    try:
        raw_items = global_config.get(section_name, "items", [])
    except Exception:
        raw_items = []
    if not isinstance(raw_items, list):
        return []
    items = []
    for item in raw_items:
        try:
            items.append(_normalize_one_dragon_custom_step(item))
        except ValueError:
            continue
    return items


def _get_one_dragon_pre_custom_steps() -> list[Dict[str, Any]]:
    return _get_one_dragon_custom_steps_from_section("OneDragonPreCustomSteps")


def _get_one_dragon_post_custom_steps() -> list[Dict[str, Any]]:
    post_items = _get_one_dragon_custom_steps_from_section("OneDragonPostCustomSteps")
    if post_items:
        return post_items
    legacy_items = _get_one_dragon_custom_steps_from_section("OneDragonCustomSteps")
    if _get_one_dragon_pre_custom_steps():
        return post_items
    return legacy_items


def _update_one_dragon_flow(
    default_steps: Any = None,
    pre_custom_steps: Any = None,
    post_custom_steps: Any = None,
) -> None:
    valid_default_keys = set((DEFAULT_CONFIG.get("OneDragonDefaultSteps") or {}).keys())

    if default_steps is not None:
        if not isinstance(default_steps, dict):
            raise ValueError("default_steps must be an object")
        for key, enabled in default_steps.items():
            if key not in valid_default_keys:
                raise ValueError(f"invalid default step: {key}")
            global_config.set("OneDragonDefaultSteps", key, "true" if _coerce_bool(enabled) else "false")

    if pre_custom_steps is not None:
        if not isinstance(pre_custom_steps, list):
            raise ValueError("pre_custom_steps must be a list")
        normalized_pre_steps = [_normalize_one_dragon_custom_step(item) for item in pre_custom_steps]
        global_config.set("OneDragonPreCustomSteps", "items", normalized_pre_steps)

    if post_custom_steps is not None:
        if not isinstance(post_custom_steps, list):
            raise ValueError("post_custom_steps must be a list")
        normalized_post_steps = [_normalize_one_dragon_custom_step(item) for item in post_custom_steps]
        global_config.set("OneDragonPostCustomSteps", "items", normalized_post_steps)

    if pre_custom_steps is not None or post_custom_steps is not None:
        global_config.set("OneDragonCustomSteps", "items", [])

    if not global_config.save():
        raise ValueError("config save failed")
