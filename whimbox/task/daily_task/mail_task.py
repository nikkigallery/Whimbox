"""自动领取邮件附件奖励"""
import time

import cv2

from whimbox.common.keybind import keybind
from whimbox.common.utils.ui_utils import skip_get_award, wait_until_appear
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import (
    STATE_TYPE_FAILED,
    TaskTemplate,
    register_step,
)
from whimbox.ui.page_assets import page_mail, page_main
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import (
    AreaMailClaimAll,
    AreaMailClaimFill,
    AreaPageTitleFeature,
    IconClickSkip,
    TextMailEmpty,
)


class MailTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="mail_task")

    def _get_claim_button_state(self):
        text_box_dict = itt.ocr_and_detect_posi(AreaMailClaimAll)
        box = text_box_dict.get("领取全部")
        if not box:
            if itt.get_text_existence(TextMailEmpty):
                return "empty", None
            title_text = itt.ocr_single_line(
                area=AreaPageTitleFeature,
                hsv_limit=([0, 0, 220], [179, 35, 255]),
            )
            if title_text.startswith("邮件0/"):
                return "empty", None
            return "unknown", None

        fill_cap = itt.capture(anchor_posi=AreaMailClaimFill.position)
        if fill_cap is None or not fill_cap.size:
            return "unknown", box
        hsv = cv2.cvtColor(fill_cap, cv2.COLOR_BGR2HSV)
        pixel_count = fill_cap.shape[0] * fill_cap.shape[1]
        gold = cv2.countNonZero(cv2.inRange(hsv, (10, 85, 130), (35, 255, 255))) / pixel_count
        gray = cv2.countNonZero(cv2.inRange(hsv, (0, 0, 85), (180, 65, 235))) / pixel_count
        if gold >= 0.2:
            return "available", box
        if gold <= 0.03 and gray >= 0.6:
            return "empty", box
        return "unknown", box

    @register_step("前往邮件页面")
    def step1(self):
        ui_control.goto_page(page_mail)
        itt.wait_until_stable(threshold=0.97)

    @register_step("领取邮件奖励")
    def step2(self):
        state, box = "unknown", None
        for attempt in range(3):
            if self.need_stop():
                return
            state, box = self._get_claim_button_state()
            if state != "unknown":
                break
            if attempt < 2:
                time.sleep(0.5)

        if state == "empty":
            self.update_task_result(message="邮箱无奖励可领取")
            return

        if state != "available" or box is None:
            self.update_task_result(status=STATE_TYPE_FAILED, message="未能识别领取全部按钮状态")
            return

        AreaMailClaimAll.click(target_box=box)
        if not skip_get_award():
            self.update_task_result(status=STATE_TYPE_FAILED, message="领取邮件奖励失败")
            return

        for _ in range(2):
            if self.need_stop():
                return
            if not wait_until_appear(IconClickSkip, retry_time=1):
                break
            itt.delay(0.5, comment="关闭邮件后续奖励弹窗")
            itt.key_press(keybind.KEYBIND_INTERACTION)

        itt.delay(0.5, comment="等待邮件页面稳定")
        self.update_task_result(message="成功领取邮件奖励")

    @register_step("退出邮件页面")
    def step3(self):
        ui_control.goto_page(page_main)


if __name__ == "__main__":
    task = MailTask(session_id="debug")
    result = task.task_run()
    print(result.to_dict())
