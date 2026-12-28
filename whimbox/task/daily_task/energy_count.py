"""快速挑战弹窗的指定次数选择。坐标基于 1920×1080 截图。"""

from __future__ import annotations

import math
import re
import time

import cv2

from whimbox.api.ocr_rapid import ocr
from whimbox.common.cvars import ANCHOR_CENTER
from whimbox.common.logger import logger
from whimbox.common.utils.asset_utils import AnchorPosi
from whimbox.common.utils.img_utils import add_padding
from whimbox.common.utils.ui_utils import wait_until_appear, wait_until_appear_then_click
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import STATE_TYPE_FAILED, TaskTemplate
from whimbox.ui.ui_assets import (
    ButtonBlessHuanjingNumMax, ButtonHuanjingCancel, ButtonHuanjingConfirm,
    ButtonJihuaNumConfirm, ButtonJihuaNumMax,
)


_JIHUA_COUNT_AREA = AnchorPosi(892, 446, 1038, 492, anchor=ANCHOR_CENTER)
_JIHUA_ENERGY_ROW_AREA = AnchorPosi(727, 612, 1208, 666, anchor=ANCHOR_CENTER)
_JIHUA_ENERGY_WIDE_AREA = AnchorPosi(600, 322, 1320, 682, anchor=ANCHOR_CENTER)
_JIHUA_MINUS_POS = (868, 468)
_JIHUA_PLUS_POS = (1062, 470)


def parse_jihua_units(raw_text: str) -> int | None:
    """解析激化数量弹窗中的份数（兼容整数及鱼类 .0kg 重量）。"""
    match = re.fullmatch(r"\s*(\d+)(?:\.0+)?\s*(?:[kK][gG])?\s*", raw_text or "")
    if not match:
        return None
    val = int(match.group(1))
    return val if 1 <= val <= 999 else None


def parse_jihua_energy_cost(row_text: str, wide_text: str = "") -> int | None:
    """从激化数量弹窗文案中提取当前预计消耗的活跃能量。"""
    row = row_text or ""
    m_row = re.search(r"(?:消耗|投入|注入)\D{0,16}(\d+)", row)
    if m_row and int(m_row.group(1)) > 0:
        return int(m_row.group(1))
    if "消耗" in row:
        m_num = re.search(r"(\d+)", row)
        if m_num and int(m_num.group(1)) > 0:
            return int(m_num.group(1))
    wide = wide_text or ""
    if wide:
        m_wide = re.search(r"(?:消耗|投入|注入)\D{0,8}(\d+)\s*(?:点|活跃能量)", wide)
        if not m_wide and "预计获得" not in wide:
            m_wide = re.search(r"(?:消耗|投入|注入)\D{0,8}(\d+)", wide)
        if m_wide and int(m_wide.group(1)) > 0:
            return int(m_wide.group(1))
    return None


def compute_jihua_desired_units(
    target_energy: int,
    current_units: int,
    current_energy_cost: int,
) -> int:
    """根据目标体力和当前显示的单份消耗反算需要投入的材料份数。"""
    if current_units <= 0 or current_energy_cost <= 0:
        raise ValueError("当前数量和消耗体力必须为正数")
    if current_energy_cost % current_units == 0:
        desired = math.ceil(target_energy / (current_energy_cost // current_units))
    else:
        desired = math.ceil(target_energy * current_units / current_energy_cost)
    return max(1, min(999, desired))


def _ocr_area_upscaled(anchor_posi: AnchorPosi) -> str:
    patch = itt.capture(anchor_posi=anchor_posi)
    if patch is None or not getattr(patch, "size", 0):
        return ""
    up = cv2.resize(patch, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(up, 12, 12, 12, 12, cv2.BORDER_REPLICATE)
    text = str(ocr.get_all_texts(padded, mode=1) or "").strip()
    if text:
        return text
    return str(ocr.get_all_texts(patch, mode=1) or "").strip()


def _ocr_jihua_count() -> tuple[int | None, str]:
    patch = itt.capture(anchor_posi=_JIHUA_COUNT_AREA)
    if patch is None or not getattr(patch, "size", 0):
        return None, ""
    raw_rec = str(
        ocr.get_all_texts(patch, mode=1, use_det=False, use_cls=False, use_rec=True) or ""
    ).strip()
    parsed = parse_jihua_units(raw_rec)
    if parsed is not None:
        return parsed, raw_rec

    up2 = cv2.resize(patch, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    raw_rec2 = str(
        ocr.get_all_texts(up2, mode=1, use_det=False, use_cls=False, use_rec=True) or ""
    ).strip()
    parsed = parse_jihua_units(raw_rec2)
    if parsed is not None:
        return parsed, raw_rec2

    up3 = cv2.resize(patch, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    padded3 = cv2.copyMakeBorder(up3, 12, 12, 12, 12, cv2.BORDER_REPLICATE)
    raw_det = str(ocr.get_all_texts(padded3, mode=1) or "").strip()
    return parse_jihua_units(raw_det), (raw_det or raw_rec2 or raw_rec)


def _select_jihua_count_by_energy(target_energy: int, fallback_count: int) -> None:
    wait_until_appear(ButtonJihuaNumConfirm, retry_time=3)
    current, raw_count = _ocr_jihua_count()
    row_text = _ocr_area_upscaled(_JIHUA_ENERGY_ROW_AREA)
    cost = parse_jihua_energy_cost(row_text)
    if cost is None:
        cost = parse_jihua_energy_cost(row_text, _ocr_area_upscaled(_JIHUA_ENERGY_WIDE_AREA))

    if current is None or cost is None:
        logger.warning(
            f"未能识别素材激化当前数量/消耗体力（current={current} raw={raw_count!r}, "
            f"cost={cost} row={row_text!r}），回退按 {fallback_count} 次点击加号"
        )
        for _ in range(max(0, fallback_count - 1)):
            itt.move_and_click(_JIHUA_PLUS_POS, anchor=ANCHOR_CENTER, delay=0.2)
        return

    desired = compute_jihua_desired_units(target_energy, current, cost)
    logger.info(
        f"素材激化数量计算：目标体力={target_energy}，当前数量={current}，"
        f"当前消耗={cost} -> 目标份数={desired}"
    )
    if desired == current:
        return

    for _ in range(3):
        diff = desired - current
        if diff == 0:
            break
        btn = _JIHUA_PLUS_POS if diff > 0 else _JIHUA_MINUS_POS
        clicks = min(abs(diff), 50)
        for _click in range(clicks):
            itt.move_and_click(btn, anchor=ANCHOR_CENTER, delay=0.12)
        time.sleep(0.25)
        nxt, _ = _ocr_jihua_count()
        if nxt is None:
            break
        if nxt == current:
            logger.info(f"当前激化材料已达可投入上限（{current} 份），停止继续增加")
            break
        current = nxt
        if current == desired:
            break


def cancel_if_energy_shortage(task: TaskTemplate) -> bool:
    """仅识别试炼弹窗右侧按钮，避免误读上方能量说明。返回 True 时结束当前子任务。"""
    if task.need_stop():
        return True
    button = itt.capture(anchor_posi=ButtonHuanjingConfirm.cap_posi)
    if button is None or not button.size:
        return task.need_stop()
    text = ocr.get_all_texts(add_padding(button, 50), mode=1)
    if "补充活跃能量" not in "".join((text or "").split()):
        return False

    # 补充和注入共用按钮位置。只点取消，不消耗道具，也不重试同一次挑战。
    message = "活跃能量不足，跳过本次试炼"
    if not wait_until_appear_then_click(ButtonHuanjingCancel):
        message += "，未能关闭试炼奖励弹窗"
    task.update_task_result(status=STATE_TYPE_FAILED, message=message)
    return True


def select_energy_count(count: int | str, *, material: bool = False) -> None:
    if count == "remaining":
        button = ButtonJihuaNumMax if material else ButtonBlessHuanjingNumMax
        if not wait_until_appear_then_click(button):
            raise RuntimeError("未找到最大次数按钮")
        return
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 99:
        raise ValueError("次数必须为 1 到 99")
    if material:
        _select_jihua_count_by_energy(target_energy=count * 10, fallback_count=count)
        return
    if count == 1:
        return
    for _ in range(count - 1):
        itt.move_and_click((1062, 528), anchor=ANCHOR_CENTER, delay=0.2)
