from whimbox.interaction.interaction_core import itt
from whimbox.common.utils.ui_utils import *
from whimbox.task.task_template import *
from whimbox.ability.ability import ability_manager
from whimbox.ability.cvar import ABILITY_NAME_SNOW

class SnowTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="SnowTask")
    
    @register_step("开启姜饼人")
    def step1(self):
        if ability_manager.is_snow:
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="之前已开启过姜饼人")
            return

        if not ability_manager.change_ability(ABILITY_NAME_SNOW):
            self.update_task_result(status=STATE_TYPE_FAILED, message="切换姜饼人能力失败")
            return STEP_NAME_FINISH
        
        itt.delay(1, comment="稍等片刻")
        # 初次确认状态，最多尝试开启两次；最后一次操作后仍需确认成功。
        for attempt in range(3):
            if self.need_stop():
                return
            if itt.get_img_existence(IconAbilitySnowQuit):
                ability_manager.is_snow = True
                self.update_task_result(message="姜饼人开启成功")
                return
            if attempt == 2:
                break
            if itt.get_img_existence(IconAbilitySnowSub):
                itt.key_press(keybind.KEYBIND_ABILITY_DERIVATION_WORLD_1)
                time.sleep(1)
                itt.key_press(keybind.KEYBIND_SPRINT)
                time.sleep(1)
        self.update_task_result(status=STATE_TYPE_FAILED, message="未确认姜饼人能力开启")
        
if __name__ == "__main__":
    ability_manager.init_need_ability([ABILITY_NAME_SNOW])
    task = SnowTask(session_id="debug")
    print(task.task_run())

        
