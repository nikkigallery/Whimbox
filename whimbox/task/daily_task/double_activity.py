"""限时双倍插队。识别区域以幻境总览/挑战页的 1280×720 客户区为基准。"""
import re

import cv2
import numpy as np

from whimbox.api.ocr_rapid import ocr
from whimbox.common.energy_allocation import is_realm_skipped
from whimbox.interaction.interaction_core import itt
from whimbox.ui.ui import ui_control
from whimbox.ui.page_assets import (page_daily_task, page_huanjing, page_huanjing_jihua,
                                    page_huanjing_bless, page_huanjing_monster, page_huanjing_weekly, AreaZxxyEnergy)


BADGES = {"weekly": (1122, 218, 135, 55), "material": (995, 472, 135, 55), "bless": (350, 472, 135, 55),
          "monster": (220, 212, 145, 60)}
PAGES = {"weekly": page_huanjing_weekly, "material": page_huanjing_jihua, "bless": page_huanjing_bless, "monster": page_huanjing_monster}
QUOTA = (400, 12, 708, 56)
ENERGY = (1100, 15, 150, 50)
BUTTON = (680, 580, 530, 75)
BADGE_TEXT = re.compile(r"[234]倍|双倍")
FRACTION = r"(\d{1,4})[/／](\d{1,4})"
LABELS = {"weekly": "深度突破", "material": "超级激化", "bless": "灵感迸发", "monster": "魔物试炼"}


def _frame():
    image = itt.capture()
    if image is None or not image.size:
        return None
    return cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA)


def _text(frame, box):
    if frame is None:
        return ""
    x, y, w, h = box
    patch = cv2.resize(frame[y:y+h, x:x+w], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    patch = cv2.copyMakeBorder(patch, 10, 10, 10, 10, cv2.BORDER_REPLICATE)
    return re.sub(r"\s+", "", ocr.get_all_texts(patch, mode=1))


def _has_badge(frame, box):
    if frame is None:
        return False
    if BADGE_TEXT.search(_text(frame, box)):
        return True
    # 总览小字难读时，活动角标的橙底和白字只用于初筛，不能作为可消费额度。
    x, y, w, h = box
    hsv = cv2.cvtColor(frame[y:y+h, x:x+w], cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, np.array([2, 75, 150]), np.array([24, 255, 255]))
    white = cv2.inRange(hsv, np.array([0, 0, 210]), np.array([180, 55, 255]))
    return cv2.countNonZero(orange) >= w*h*0.16 and cv2.countNonZero(white) >= 40


def detect_active():
    ui_control.goto_page(page_huanjing)
    itt.wait_until_stable(timeout=2)
    frame = _frame()
    return [kind for kind, box in BADGES.items() if _has_badge(frame, box)]


def quota_from_text(kind, text):
    """额度不是当前体力，也不是无畏心芒的普通每日挑战次数。"""
    title = LABELS[kind]
    unit = "能量|点数" if kind == "material" else "次数"
    marker = rf"(?:高倍|双倍|{title})"
    values = []
    for match in re.finditer(rf"{marker}[^\d/／]{{0,14}}(?:{unit})[^\d/／]{{0,8}}{FRACTION}", text):
        n, total = map(int, match.groups())
        if 0 <= n <= total and total > 0:
            values.append(n)
    if values:
        return next((v for v in values if v > 0), 0)
    if re.search(r"(?:今日|本周|回流|高倍|双倍).{0,14}已用完", text):
        return 0
    return None


def _bonus_item(kind, prefs, stopped, weekly_targets=()):
    if is_realm_skipped(kind, prefs):
        return None
    if kind == "weekly":
        target, cost = list(weekly_targets), 60
    elif kind == "material":
        target, cost = "闪亮泡泡", 10
    else:
        target = prefs["default_" + kind]
        cost = 20 if kind == "monster" and target == "无畏心芒" else 40
    ui_control.goto_page(PAGES[kind])
    itt.wait_until_stable(timeout=2)
    for attempt in range(2):
        if stopped():
            return None
        frame = _frame()
        quota = quota_from_text(kind, _text(frame, QUOTA))
        energy_match = re.fullmatch(r"[^\d]*(\d{1,4})[/／](\d{1,4})[^\d]*", _text(frame, ENERGY))
        if quota == 0:
            return None
        if quota is None and attempt and BADGE_TEXT.search(_text(frame, BUTTON)):
            quota = 10 if kind == "material" else 1
        if energy_match and quota is not None:
            energy = int(energy_match[1])
            runs = min(energy // cost, quota // 10 if kind == "material" else quota,
                       3 if target == "无畏心芒" else 99)
            if runs:
                return dict(type=kind, target=target, count=runs, bonus_energy=energy, cost=cost)
            return None
        if not attempt:
            itt.delay(0.35)
    return None


def credited_runs(item, log):
    # 材料库存、关卡可用次数等都可能让实际执行量少于请求量。
    try:
        ui_control.goto_page(page_daily_task)
        remaining = int(itt.ocr_single_line(AreaZxxyEnergy).split("/")[0].strip())
        spent = max(0, item["bonus_energy"] - remaining)
        return min(item["count"], (spent + item["cost"] - 1) // item["cost"])
    except Exception as exc:
        log(f"双倍挑战已成功，但未读到结算体力；按本次请求次数抵扣，避免重复消耗：{exc}")
        return item["count"]


def iter_energy_steps(enabled, prefs, credits, stopped, log):
    weekly = [s for s in enabled if s["type"] == "weekly"]
    rest = [s for s in enabled if s["type"] != "weekly"]
    weekly_targets = weekly[0]["target"] if weekly else []
    has_bonus_candidate = bool(weekly_targets) or any(
        not is_realm_skipped(kind, prefs) for kind in ("material", "bless", "monster")
    )
    if prefs["double_priority"] and has_bonus_candidate and not stopped():
        try:
            active = detect_active()
        except Exception as exc:
            log(f"未能识别双倍活动，继续原体力计划：{exc}")
            active = []
        for kind in active:
            if stopped():
                return
            if kind == "weekly" and not weekly_targets:
                continue
            if is_realm_skipped(kind, prefs):
                log(f"{LABELS[kind]}：已设置不做，跳过双倍活动")
                continue
            try:
                item = _bonus_item(kind, prefs, stopped, weekly_targets)
            except Exception as exc:
                log(f"{LABELS[kind]}双倍额度识别异常：{exc}")
                continue
            if item:
                yield item, False
            elif not stopped():
                log(f"{LABELS[kind]}：未确认可用双倍额度或体力，不额外挑战")
    # credits 在 yield 后由调用方按已完成数量写入，每个额度只抵扣一次。
    pending = list(weekly)  # 周本也等所有活动处理完；已有进度由周本任务重新读取。
    for item in rest:
        kind, target, count = item["type"], item["target"], item["count"]
        if count == "remaining" and kind == "monster" and target == "无畏心芒" and credits.get((kind, target), 0) >= 3:
            continue
        if isinstance(count, int):
            key = (kind, target)
            used = min(credits.get(key, 0), count)
            if used:
                credits[key] -= used
                if used == count:
                    continue
                item = {**item, "count": count - used}
        pending.append(item)
    for i, item in enumerate(pending):
        yield item, i + 1 < len(pending) and pending[i + 1]["type"] == item["type"]
