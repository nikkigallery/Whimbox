import time

import cv2
import numpy as np

from whimbox.ability.ability import ability_manager
from whimbox.ability.cvar import ABILITY_NAME_SYLVAN_GLOW
from whimbox.common.logger import logger
from whimbox.common.utils.asset_utils import ANCHOR_BOTTOM_RIGHT, AnchorPosi
from whimbox.common.utils.img_utils import crop
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import (
    STATE_TYPE_FAILED,
    STATE_TYPE_SUCCESS,
    STEP_NAME_FINISH,
    TaskTemplate,
    register_step,
)
from whimbox.ui.page_assets import page_main
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import AreaAbilityButton, IconAbilitySylvanGlow

# 1080p 基准下，主能力按钮中心为 (1654, 992)，衍生键徽标行位于上方 58.5px (y ≈ 933)。
# 截取 150x48 区域后缩放到 720p 等效的 100x32 尺寸，中心点固定为 (50, 16)。
_MAIN_CX = (AreaAbilityButton.position.x1 + AreaAbilityButton.position.x2) // 2
_MAIN_CY = (AreaAbilityButton.position.y1 + AreaAbilityButton.position.y2) // 2
_BADGE_ROW_Y = _MAIN_CY - 59
_SUB_BADGE_PATCH_AREA = AnchorPosi(
    _MAIN_CX - 75,
    _BADGE_ROW_Y - 24,
    _MAIN_CX + 75,
    _BADGE_ROW_Y + 24,
    anchor=ANCHOR_BOTTOM_RIGHT,
)
_PATCH_720P_SIZE = (100, 32)
_PATCH_CENTRE = (50.0, 16.0)
_POSITION_TOLERANCE = (6.0, 5.0)

# 徽标检测阈值（基于 720p 尺度）：不透明近白底块 + 内部深色按键字符空洞
_BADGE_V = 225
_BADGE_S = 45
_HOLE_AREA = (2, 60)
_HOLE_MAX_W = 12
_HOLE_H = (3, 11)
_BADGE_BOX = (13, 12)
_BADGE_FILL = 0.6
_PLATEAU_MAX_S = 20
_GLYPH_CONTRAST = 30
_CONFIRM_FRAMES = 3


def detect_sub_badges(cap: np.ndarray) -> list[tuple[float, float]]:
    """检测主能力按钮上方衍生键行中的按键徽标中心坐标（返回 100x32 局部坐标）。"""
    if cap is None or cap.size == 0:
        return []
    patch = crop(cap, _SUB_BADGE_PATCH_AREA)
    if patch is None or patch.size == 0:
        return []
    bgr = patch[:, :, :3]
    scaled = cv2.resize(bgr, _PATCH_720P_SIZE, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(scaled, cv2.COLOR_BGR2HSV)
    bright = ((hsv[..., 2] >= _BADGE_V) & (hsv[..., 1] <= _BADGE_S)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(1 - bright, connectivity=4)
    height, width = bright.shape
    found: list[tuple[float, float]] = []
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        if x == 0 or y == 0 or x + w >= width or y + h >= height:
            continue
        if not (_HOLE_AREA[0] <= area <= _HOLE_AREA[1] and w <= _HOLE_MAX_W and _HOLE_H[0] <= h <= _HOLE_H[1]):
            continue
        hx, hy = x + w / 2.0, y + h / 2.0
        bw, bh = max(_BADGE_BOX[0], w + 6), max(_BADGE_BOX[1], h + 5)
        bx0, by0 = max(0, round(hx - bw / 2.0)), max(0, round(hy - bh / 2.0))
        box = bright[by0:by0 + bh, bx0:bx0 + bw]
        holes = labels[by0:by0 + bh, bx0:bx0 + bw] == index
        rest = box.size - int(holes.sum())
        if rest <= 0 or float(box[~holes].sum()) / rest < _BADGE_FILL:
            continue
        plateau = box.astype(bool) & ~holes
        values = hsv[by0:by0 + bh, bx0:bx0 + bw]
        plateau_v = float(values[..., 2][plateau].mean())
        if (
            float(values[..., 1][plateau].mean()) > _PLATEAU_MAX_S
            or float(hsv[..., 2][labels == index].mean()) > plateau_v - _GLYPH_CONTRAST
        ):
            continue
        found.append((hx, hy))

    merged: list[tuple[float, float]] = []
    for point in found:
        for item in merged:
            if abs(item[0] - point[0]) <= 6.0 and abs(item[1] - point[1]) <= 5.0:
                break
        else:
            merged.append(point)
    return merged


def classify_sylvan_glow_state(cap: np.ndarray) -> str:
    """判断「栖林沐光」当前状态：active / inactive / unknown。

    未开启时衍生键行没有按键徽标；开启后中间出现 1 个衍生聚虫键徽标。
    """
    if cap is None or not page_main.is_current_page(itt, cap=cap):
        return "unknown"
    if not ability_manager.check_current_ability(IconAbilitySylvanGlow, cap=cap):
        return "unknown"
    badges = detect_sub_badges(cap)
    cx, cy = _PATCH_CENTRE
    tx, ty = _POSITION_TOLERANCE
    near_row = [(x, y) for x, y in badges if abs(y - cy) <= ty + 2.0]
    if any(abs(x - cx) <= tx and abs(y - cy) <= ty for x, y in badges) and len(near_row) == 1:
        return "active"
    if not near_row:
        return "inactive"
    return "unknown"


class SylvanGlowTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="SylvanGlowTask")

    def _observe_state(self, timeout: float = 3.0, want: str | None = None) -> str:
        deadline = time.monotonic() + timeout
        last_state = "unknown"
        streak = 0
        while not self.need_stop() and time.monotonic() < deadline:
            cap = itt.capture()
            state = classify_sylvan_glow_state(cap)
            if state != "unknown" and state == last_state:
                streak += 1
            elif state != "unknown":
                last_state = state
                streak = 1
            else:
                last_state = "unknown"
                streak = 0
            if streak >= _CONFIRM_FRAMES and (want is None or state == want):
                return state
            time.sleep(0.15)
        return last_state if streak >= _CONFIRM_FRAMES else "unknown"

    @register_step("开启引蝶能力")
    def step1(self):
        if ability_manager.is_sylvan_glow:
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="之前已开启过引蝶能力")
            return

        if not ability_manager.change_ability(ABILITY_NAME_SYLVAN_GLOW):
            self.update_task_result(status=STATE_TYPE_FAILED, message="切换引蝶套能力失败")
            return STEP_NAME_FINISH

        itt.delay(0.8, comment="等待引蝶套能力界面稳定")
        state = self._observe_state(timeout=3.0)
        if self.need_stop():
            return
        if state == "active":
            ability_manager.is_sylvan_glow = True
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="引蝶能力已处于开启状态")
            return
        if state != "inactive":
            self.update_task_result(
                status=STATE_TYPE_FAILED,
                message="未能确认引蝶能力当前状态，为防误触未执行按键",
            )
            return STEP_NAME_FINISH

        # 第一次右键进入循环姿势（LoopStart），随后需第二次右键退出循环完成开启
        itt.right_click()
        pressed_at = time.monotonic()
        last_exit_press = 0.0
        exit_presses = 0
        deadline = pressed_at + 18.0
        active_streak = 0
        inactive_streak = 0

        while not self.need_stop() and time.monotonic() < deadline:
            cap = itt.capture()
            if cap is None:
                break
            if page_main.is_current_page(itt, cap=cap):
                st = classify_sylvan_glow_state(cap)
                if st == "active":
                    active_streak += 1
                    inactive_streak = 0
                    if active_streak >= _CONFIRM_FRAMES:
                        ability_manager.is_sylvan_glow = True
                        logger.info(f"引蝶能力开启成功（补按退出循环 {exit_presses} 次）")
                        itt.delay(1.0, comment="等待引蝶能力后摇结束")
                        self.update_task_result(status=STATE_TYPE_SUCCESS, message="引蝶能力开启成功")
                        return
                else:
                    active_streak = 0
                    inactive_streak = inactive_streak + 1 if st == "inactive" else 0
                    now = time.monotonic()
                    # 关闭演出动画时主界面 HUD 仍可见，但衍生键尚未出现，需再按一次右键退出循环
                    if (
                        st == "inactive"
                        and inactive_streak >= 6
                        and exit_presses < 2
                        and now - pressed_at >= 4.2
                        and now - last_exit_press >= 5.0
                    ):
                        itt.right_click()
                        last_exit_press = time.monotonic()
                        exit_presses += 1
                        inactive_streak = 0
            else:
                active_streak = 0
                inactive_streak = 0
                now = time.monotonic()
                # 开启演出动画时主界面 HUD 会隐藏，等待约 2.3s 进入可操作阶段后再按右键退出循环
                if exit_presses < 3 and now - pressed_at >= 2.3 and now - last_exit_press >= 2.5:
                    itt.right_click()
                    last_exit_press = time.monotonic()
                    exit_presses += 1
            time.sleep(0.25)

        if self.need_stop():
            return

        ui_control.ensure_page(page_main)
        if self._observe_state(timeout=2.5, want="active") == "active":
            ability_manager.is_sylvan_glow = True
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="引蝶能力开启成功")
            return

        self.update_task_result(
            status=STATE_TYPE_FAILED,
            message="已触发引蝶能力，但未能确认衍生聚虫按钮出现",
        )


if __name__ == "__main__":
    ability_manager.init_need_ability([ABILITY_NAME_SYLVAN_GLOW])
    task = SylvanGlowTask(session_id="debug")
    print(task.task_run())
