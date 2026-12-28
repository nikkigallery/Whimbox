'''魔物试炼幻境'''
from whimbox.task.task_template import *
from whimbox.ui.ui import ui_control
from whimbox.ui.page_assets import *
from whimbox.common.utils.ui_utils import *
from whimbox.common.cvars import DEBUG_MODE
from whimbox.config.config import global_config
from whimbox.task.daily_task.energy_count import cancel_if_energy_shortage, select_energy_count
from whimbox.task.daily_task.trial_selection import retry_missing_quick_play, select_trial_level

class MonsterTask(TaskTemplate):
    def __init__(self, session_id, level_name=None, count=None, keep_page=False, *, fallback_levels=None):
        super().__init__(session_id=session_id, name="monster_task")
        if not level_name:
            self.level_name = global_config.get("OneDragon", "monster_target")
        else:
            self.level_name = level_name
        if '|' in self.level_name:
            self.level_name = self.level_name.split('|')[0].strip()
        self.count = count
        self.keep_page = keep_page
        self.fallback_levels = fallback_levels
    

    @register_step("正在前往魔物试炼幻境")
    def step1(self):
        if self.level_name == '不做魔物试炼幻境':
            self.update_task_result(status=STATE_TYPE_FAILED, message="已设置不做魔物试炼幻境，跳过")
            return STEP_NAME_FINISH
        ui_control.goto_page(page_huanjing_monster)
    

    @register_step("选择试炼")
    def step2(self):
        return select_trial_level(self, self.level_name, self.fallback_levels)
        
    
    @register_step("开始快速挑战")
    def step3(self):
        if not wait_until_appear_then_click(ButtonBlessHuanjingQuickPlay):
            return retry_missing_quick_play(self)
        time.sleep(0.5) #等待窗口弹出
        # 如果当前幻境就是默认消耗体力的幻境，就把次数调到最大
        default_energy_cost = global_config.get("OneDragon", "energy_cost")
        if self.count is not None:
            select_energy_count(self.count)
        elif default_energy_cost == "魔物试炼幻境":
            self.log_to_gui("已允许消耗所有活跃能量！")
            if not DEBUG_MODE:
                wait_until_appear_then_click(ButtonBlessHuanjingNumMax)
                time.sleep(0.2)
            else:
                self.log_to_gui("debug下，不消耗所有能量，为了能多测几次")
        if cancel_if_energy_shortage(self):
            return STEP_NAME_FINISH
        if not wait_until_appear_then_click(ButtonHuanjingConfirm):
            self.update_task_result(status=STATE_TYPE_FAILED, message="未找到注入能量按钮")
            wait_until_appear_then_click(ButtonHuanjingCancel)
            return "step5"

    @register_step("等待挑战完成")
    def step4(self):
        if skip_get_award():
            self.update_task_result(message="魔物试炼幻境完成")
        elif cancel_if_energy_shortage(self):
            return STEP_NAME_FINISH
        else:
            self.update_task_result(status=STATE_TYPE_FAILED, message="领取魔物试炼幻境奖励失败")

    @register_step("退出魔物试炼幻境")
    def step5(self):
        if not self.keep_page:
            ui_control.goto_page(page_main)


if __name__ == "__main__":
    monster_task = MonsterTask(session_id="debug")
    monster_task.task_run()
        



