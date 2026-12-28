# 每周幻境

import json
import os

from whimbox.task.task_template import *
from whimbox.common.path_lib import ASSETS_PATH
from whimbox.ui.page_assets import page_daily_task, page_huanjing_weekly
from whimbox.ui.ui import ui_control
from whimbox.interaction.interaction_core import itt
from whimbox.ui.ui_assets import *
from whimbox.common.utils.ui_utils import *
from whimbox.task.daily_task.energy_count import cancel_if_energy_shortage


def _load_realm_options():
    try:
        path = os.path.join(ASSETS_PATH, "setting_options.json")
        with open(path, "r", encoding="utf-8") as f:
            options = json.load(f).get("realm_target", [])
        return [item for item in options if item not in ("全部", "不做周本")]
    except Exception:
        return ["奇格格达", "卷卷"]


def _normalize_realm_targets(realm_target):
    all_targets = _load_realm_options()
    if isinstance(realm_target, list):
        return list(dict.fromkeys(item for item in realm_target if item in all_targets))
    if realm_target == "全部":
        return all_targets
    if realm_target == "不做周本" or not realm_target:
        return []
    return [realm_target] if realm_target in all_targets else []


def read_weekly_realm_count():
    """读取奇想日历里的周本总进度，不判断具体副本是否完成。"""
    ui_control.goto_page(page_daily_task)
    for attempt in range(2):
        text = itt.ocr_single_line(AreaWeeklyCountText)
        normalized = (text or "").replace("v", "").replace("V", "").replace(" ", "").replace("／", "/")
        try:
            completed, total = map(int, normalized.split("/"))
            if total > 0 and 0 <= completed <= total:
                return completed, total
        except ValueError:
            pass
        if attempt == 0:
            itt.delay(0.25, is_log=False)
    raise ValueError(f"每周幻境完成数量识别异常：{text}")


class WeeklyRealmTask(TaskTemplate):
    def __init__(self, session_id, realm_target=None, *, max_runs=None):
        super().__init__(session_id=session_id, name="weekly_realm_task")
        if realm_target is None:
            realm_target = global_config.get("OneDragon", "realm_target")
        self.realm_target = _normalize_realm_targets(realm_target)
        self.max_runs = max_runs
        self.bless_sparkle_full = False

    @register_step()
    def step1(self):
        if len(self.realm_target) == 0:
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="已设置不做周本，跳过")
            return STEP_NAME_FINISH
        self.log_to_gui("检查周本完成情况")
        finished_count, total_count = read_weekly_realm_count()
        self.needed_completions = min(len(self.realm_target), total_count) - finished_count
        if getattr(self, "max_runs", None) is not None:
            self.needed_completions = min(self.needed_completions, self.max_runs)
        self.log_to_gui(f"每周幻境完成情况：{finished_count}/{total_count}，已选 {len(self.realm_target)} 个")
        if self.needed_completions <= 0:
            self.update_task_result(message="已达到配置的周本完成数量，跳过", data=True)
            return STEP_NAME_FINISH
    
    @register_step("前往心之突破幻境")
    def step2(self):
        ui_control.goto_page(page_huanjing_weekly)
    
    def quick_challenge(self, level_name):
        self.log_to_gui(f"快速挑战{level_name}")
        if not scroll_find_click(AreaBlessHuanjingLevelsSelect, level_name, str_match_mode=1):
            self.log_to_gui(f"未找到{level_name}", is_error=True)
            return False
        if not wait_until_appear_then_click(ButtonBlessHuanjingQuickPlay):
            self.log_to_gui("未找到快速挑战按钮", is_error=True)
            return False
        else:
            itt.delay(0.5, comment="等待窗口弹出")
            if cancel_if_energy_shortage(self):
                return STEP_NAME_FINISH
            if not wait_until_appear_then_click(ButtonHuanjingConfirm):
                self.log_to_gui("未找到注入能量按钮", is_error=True)
                wait_until_appear_then_click(ButtonHuanjingCancel)
                return False
            else:
                itt.delay(0.5)
                itt.wait_until_stable()
                self.log_to_gui("判断闪光是否已满")
                text_box_dict = itt.ocr_and_detect_posi(AreaBlessHuanjingFullWarning)
                logger.info(f"祝福闪光溢出OCR结果: {text_box_dict}")
                if "祝福闪光数量溢出" in text_box_dict:
                    self.bless_sparkle_full = True
                    self.log_to_gui("祝福闪光数量溢出", is_error=True)
                    self.update_task_result(
                        status=STATE_TYPE_FAILED,
                        message="祝福闪光数量溢出",
                        data={"bless_sparkle_full": True},
                    )
                    cancel_box = text_box_dict.get("取消")
                    if cancel_box is not None:
                        try:
                            AreaBlessHuanjingFullWarning.click(target_box=cancel_box)
                        except Exception as exc:
                            logger.warning(f"关闭祝福闪光溢出提示失败: {exc}")
                    else:
                        self.log_to_gui("未识别到溢出提示的取消按钮", is_error=True)
                    try:
                        wait_until_appear_then_click(ButtonHuanjingCancel)
                    except Exception as exc:
                        logger.warning(f"退出周本快速挑战失败: {exc}")
                    return False

        if skip_get_award():
            self.log_to_gui(f"{level_name}完成")
            return True
        elif cancel_if_energy_shortage(self):
            return STEP_NAME_FINISH
        else:
            raise Exception("领取奖励失败")

    @register_step("开始快速挑战每周幻境")
    def step3(self):
        newly_completed = 0
        recover_page = False
        for realm_name in self.realm_target:
            if self.need_stop():
                return STEP_NAME_FINISH
            try:
                if recover_page:
                    ui_control.ensure_page(page_huanjing_weekly)
                completed = self.quick_challenge(realm_name)
            except Exception as exc:
                if self.need_stop():
                    return STEP_NAME_FINISH
                logger.warning(f"{realm_name}快速挑战异常: {exc}")
                self.log_to_gui(f"{realm_name}快速挑战异常，继续检查其他周本", is_error=True)
                completed = False
            if completed == STEP_NAME_FINISH or self.bless_sparkle_full:
                return STEP_NAME_FINISH
            recover_page = not completed
            newly_completed += int(completed)
            if getattr(self, "max_runs", None) is not None and newly_completed >= self.needed_completions:
                break

        if self.need_stop():
            return STEP_NAME_FINISH
        if newly_completed < self.needed_completions:
            self.update_task_result(
                status=STATE_TYPE_FAILED,
                message=f"已尝试所选周本，本次确认完成 {newly_completed} 个，原计划还需 {self.needed_completions} 个",
            )
            return STEP_NAME_FINISH

    @register_step("完成每周幻境")
    def step4(self):
        self.update_task_result(message="每周幻境已完成", data=True)

if __name__ == "__main__":
    task = WeeklyRealmTask(session_id="debug")
    task_result = task.task_run()
    print(task.task_result)


