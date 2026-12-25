"""领取大月卡（奇迹之旅与乐园构想）奖励"""
import time

from whimbox.common.utils.ui_utils import *
from whimbox.task.task_template import *
from whimbox.ui.page_assets import *
from whimbox.ui.ui import ui_control

MAX_PARADISE_CLAIMS = 5
PARADISE_AWARD_HSV_LIMIT = ([0, 0, 220], [179, 40, 255])


class MonthlyPassTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="monthly_pass_task")

    def _skip_monthly_intro_if_needed(self):
        if wait_until_appear(IconSkip, retry_time=1):
            itt.key_down(keybind.KEYBIND_INTERACTION)
            time.sleep(3)
            itt.key_up(keybind.KEYBIND_INTERACTION)
            wait_until_appear_then_click(TextMonthlyStart)
            itt.delay(1)

    def _detect_current_page(self, retry_time=3):
        for attempt in range(retry_time):
            if self.need_stop():
                return None
            if ui_control.verify_page(page_paradise):
                return "paradise"
            if ui_control.verify_page(page_monthly_pass):
                return "travel"
            if itt.get_text_existence(TextMonthlyPassTab1) or itt.get_text_existence(TextMonthlyPassTab2):
                return "travel"
            if itt.get_text_existence(TextParadiseTaskTab):
                return "paradise"
            if attempt + 1 < retry_time:
                time.sleep(0.5)
        return None

    def _claim_travel_rewards(self):
        claimed = False
        if wait_until_appear_then_click(TextMonthlyPassTab2):
            if wait_until_appear_then_click(ButtonMonthlyPassAward):
                # 旅行任务通常只加阅历，不一定弹出领奖弹窗；不因无弹窗中断后续领取。
                skip_get_award()
                claimed = True
            time.sleep(0.5)
            if wait_until_appear_then_click(TextMonthlyPassTab1):
                if wait_until_appear_then_click(ButtonMonthlyPassAward):
                    if not skip_get_award():
                        return claimed, True
                    claimed = True
        return claimed, False

    def _dismiss_award_popups(self):
        # 兼容有领奖弹窗和无领奖弹窗两种情况；若连弹多个弹窗则依次关闭。
        for _ in range(4):
            if self.need_stop():
                return
            if not wait_until_appear(IconClickSkip, retry_time=1):
                break
            itt.delay(0.5, comment="关闭乐园构想奖励弹窗")
            itt.key_press(keybind.KEYBIND_INTERACTION)

    def _claim_paradise_rewards(self):
        if not wait_until_appear_then_click(TextParadiseTaskTab):
            return False, False
        itt.delay(0.5, comment="等待乐园纪事页面加载")
        claimed = False
        for _ in range(MAX_PARADISE_CLAIMS):
            if self.need_stop():
                return claimed, False
            if not scroll_find_click(
                AreaParadiseAward,
                "一键领取",
                hsv_limit=PARADISE_AWARD_HSV_LIMIT,
                need_scroll=False,
            ):
                return claimed, False
            self._dismiss_award_popups()
            claimed = True
            itt.delay(0.8, comment="等待乐园构想奖励刷新")
        if scroll_find_click(
            AreaParadiseAward,
            "一键领取",
            hsv_limit=PARADISE_AWARD_HSV_LIMIT,
            need_scroll=False,
        ):
            return claimed, True
        return claimed, False

    def _switch_to_other_page(self, target_kind):
        if target_kind == "paradise":
            if not wait_until_appear_then_click(TextMonthlyToParadise, retry_time=2):
                return "unavailable"
            itt.delay(0.8, comment="等待切换到乐园构想")
            for attempt in range(4):
                if self.need_stop():
                    return "failed"
                if self._detect_current_page(retry_time=1) == "paradise":
                    return "ready"
                if ui_control.verify_page(page_main):
                    return "unavailable"
                if attempt < 3:
                    time.sleep(0.5)
            return "unavailable" if self._detect_current_page(retry_time=1) == "travel" else "failed"

        if not wait_until_appear_then_click(TextMonthlyToTravel, retry_time=2):
            return "failed"
        itt.delay(0.8, comment="等待切换到奇迹之旅")
        self._skip_monthly_intro_if_needed()
        return "ready" if self._detect_current_page(retry_time=4) == "travel" else "failed"

    @register_step("打开奇迹之旅")
    def step1(self):
        back_to_page_main()
        itt.key_press(keybind.KEYBIND_MONTHLY_PASS)
        itt.delay(1)
        self._skip_monthly_intro_if_needed()

    @register_step("领取奖励")
    def step2(self):
        first_kind = self._detect_current_page()
        if first_kind is None:
            self.update_task_result(status=STATE_TYPE_FAILED, message="未能识别奇迹之旅或乐园构想页面")
            return

        travel_claimed = False
        paradise_claimed = False
        paradise_available = True

        def claim_for(kind):
            nonlocal travel_claimed, paradise_claimed
            if kind == "travel":
                claimed, failed = self._claim_travel_rewards()
                travel_claimed = travel_claimed or claimed
                return failed, "领取奇迹之旅奖励失败"
            claimed, failed = self._claim_paradise_rewards()
            paradise_claimed = paradise_claimed or claimed
            return failed, "领取乐园构想奖励失败"

        failed, err_msg = claim_for(first_kind)
        if failed:
            self.update_task_result(status=STATE_TYPE_FAILED, message=err_msg)
            return

        other_kind = "paradise" if first_kind == "travel" else "travel"
        switch_res = self._switch_to_other_page(other_kind)
        if switch_res == "ready":
            failed, err_msg = claim_for(other_kind)
            if failed:
                self.update_task_result(status=STATE_TYPE_FAILED, message=err_msg)
                return
        elif switch_res == "unavailable":
            paradise_available = False
            self.log_to_gui("乐园构想入口不可用，已跳过")
        elif other_kind == "travel":
            self.update_task_result(status=STATE_TYPE_FAILED, message="未能切换到奇迹之旅页面")
            return
        else:
            paradise_available = False
            self.log_to_gui("未能切换到乐园构想页面，已跳过")

        if travel_claimed and paradise_claimed:
            message = "成功领取奇迹之旅与乐园构想奖励"
        elif travel_claimed:
            message = "成功领取奇迹之旅奖励"
        elif paradise_claimed:
            message = "成功领取乐园构想奖励"
        elif paradise_available:
            message = "奇迹之旅与乐园构想均无奖励可领取"
        else:
            message = "奇迹之旅无奖励可领取"
        self.update_task_result(message=message)

    @register_step("退出奇迹之旅")
    def step3(self):
        ui_control.goto_page(page_main)


if __name__ == "__main__":
    task = MonthlyPassTask(session_id="debug")
    result = task.task_run()
    print(result.to_dict())
