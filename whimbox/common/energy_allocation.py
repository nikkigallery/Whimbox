"""一条龙体力分配配置的校验与默认值。"""

import json
import os

from whimbox.common.path_lib import ASSETS_PATH


DEFAULT_MATERIAL_COST = "数量最多的材料"
SKIP_REALM_OPTION = "不做"


DEFAULT_ITEMS = [
    {"id": "weekly", "type": "weekly", "enabled": True, "target": ["创造的空洞"], "count": 1},
    {"id": "monster", "type": "monster", "enabled": True, "target": "无畏心芒", "count": 3},
    {"id": "zhaoxi", "type": "zhaoxi", "enabled": True, "target": "", "count": 1},
    {"id": "material", "type": "material", "enabled": True, "target": "闪亮泡泡", "count": "remaining"},
]

OPTION_KEYS = {
    "weekly": "realm_target",
    "monster": "monster_target",
    "bless": "bless_target",
    "material": "jihua_target",
}


def energy_options():
    with open(os.path.join(ASSETS_PATH, "setting_options.json"), encoding="utf-8") as file:
        source = json.load(file)
    return {
        kind: [str(value) for value in source[key] if not str(value).startswith("不做")]
        for kind, key in OPTION_KEYS.items()
    }


DEFAULT_LEVELS = {"monster": "无畏心芒", "bless": "理想之城"}


def default_level_options(kind, options=None):
    source = energy_options() if options is None else options
    return [SKIP_REALM_OPTION, *source[kind]]


def realm_preferences(config):
    section = "OneDragonEnergyAllocation"
    options = energy_options()
    prefs = {"double_priority": config.get_bool(section, "double_priority", True)}
    for kind, default in DEFAULT_LEVELS.items():
        key = "default_" + kind
        value = config.get(section, key, default)
        prefs[key] = value if value in default_level_options(kind, options) else default
    raw_cost = config.get(section, "material_cost", DEFAULT_MATERIAL_COST)
    try:
        prefs["material_cost"] = normalize_material_cost(raw_cost)
    except ValueError:
        prefs["material_cost"] = DEFAULT_MATERIAL_COST
    return prefs


def is_realm_skipped(kind, prefs):
    if kind == "material":
        return prefs.get("material_cost") == SKIP_REALM_OPTION
    if kind in DEFAULT_LEVELS:
        return prefs.get("default_" + kind) == SKIP_REALM_OPTION
    return False


def material_cost_options():
    with open(os.path.join(ASSETS_PATH, "material.json"), encoding="utf-8") as file:
        materials = json.load(file)
    return [SKIP_REALM_OPTION, DEFAULT_MATERIAL_COST] + [
        name for name, data in materials.items() if data.get("jihua") is True
    ]


def normalize_material_cost(raw):
    if not isinstance(raw, str) or raw not in material_cost_options():
        raise ValueError(f"不支持的激化消耗材料: {raw}")
    return raw


def normalize_energy_items(raw):
    """固定前三项不可移动；旧版多条周本合并为第一项的多选目标。"""
    if not isinstance(raw, list) or len(raw) < 3:
        raise ValueError("体力分配至少需要前三个固定项目")
    options = energy_options()
    result = []
    seen_ids = set()
    weekly_targets = []
    disabled_weekly_targets = []
    for index, value in enumerate(raw):
        if not isinstance(value, dict):
            raise ValueError("体力分配项目必须是对象")
        kind = str(value.get("type") or "")
        item_id = str(value.get("id") or "").strip()
        if index < 3 and (item_id, kind) != (("weekly", "weekly"), ("monster", "monster"), ("zhaoxi", "zhaoxi"))[index]:
            raise ValueError("前三个固定项目不能删除或调整顺序")
        if not item_id or item_id in seen_ids or (index >= 3 and kind not in OPTION_KEYS):
            raise ValueError("体力分配项目类型或 ID 无效")
        seen_ids.add(item_id)
        enabled = value.get("enabled") is True
        if kind == "weekly":
            count = value.get("count", 1)
            if type(count) is not int or count != 1:
                raise ValueError("每个周本只能做 1 次")
            targets = value.get("target")
            if isinstance(targets, str):
                targets = [targets]
            if not isinstance(targets, list) or any(target not in options[kind] for target in targets):
                raise ValueError(f"不支持的周本目标: {targets}")
            if index == 0:
                result.append({"id": item_id, "type": kind, "enabled": False, "count": 1})
            result[0]["enabled"] |= enabled
            (weekly_targets if enabled else disabled_weekly_targets).extend(targets)
            continue
        target = str(value.get("target") or "")
        if kind in OPTION_KEYS and target not in options[kind]:
            raise ValueError(f"不支持的副本目标: {target}")
        if kind == "zhaoxi":
            target, count = "", 1
        else:
            raw_count = value.get("count", 1)
            if raw_count == "remaining":
                if index != len(raw) - 1:
                    raise ValueError("只有最后一项非周本副本可以消耗剩余体力")
                count = "remaining"
            else:
                if isinstance(raw_count, bool) or not isinstance(raw_count, int) or not 1 <= raw_count <= 99:
                    raise ValueError("副本次数必须为 1 到 99")
                if kind == "monster" and target == "无畏心芒" and raw_count > 3:
                    raise ValueError("无畏心芒最多 3 次")
                count = raw_count
        result.append({"id": item_id, "type": kind, "enabled": enabled,
                       "target": target, "count": count})
    result[0]["target"] = list(dict.fromkeys(weekly_targets if result[0]["enabled"] else disabled_weekly_targets))
    return result
