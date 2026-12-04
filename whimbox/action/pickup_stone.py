from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH, TaskTemplate, register_step
from whimbox.interaction.interaction_core import itt
from whimbox.ui.ui_assets import *
from whimbox.common.utils.utils import is_chinese
from whimbox.common.keybind import keybind
from whimbox.common.utils.ui_utils import wait_until_appear
import time, re
from whimbox.map.track import material_track
from whimbox.ability.cvar import ABILITY_NAME_STONE
from whimbox.ability.ability import ability_manager

class PickupStoneTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="pickup_stone_task")
        self.material_count_dict = {}

    @register_step("开始采集")
    def step1(self):
        if not ability_manager.change_ability(ABILITY_NAME_STONE):
            self.update_task_result(status=STATE_TYPE_FAILED, message="切换鉴石能力失败")
            return STEP_NAME_FINISH
        
        retry_time = 2
        ability_active_times = 0
        while not self.need_stop():
            if material_track.is_ability_active():
                ability_active_times += 1
                if ability_active_times > 2:
                    itt.right_click()
                    time.sleep(0.5) # 等待采集结果文字出现
                    texts = itt.ocr_multiple_lines(AreaMaterialGetText)
                    for text in texts:
                        if "精粹" in text or "心得" in text or "种子" in text:
                            continue
                        else:
                            pattern = r"^(.+?)[×xX]([0-9]+(?:\.[0-9]+)?)$"
                            match = re.match(pattern, text)
                            if match:
                                pickup_item = match.group(1)
                                if pickup_item in self.material_count_dict:
                                    self.material_count_dict[pickup_item] += 1
                                else:
                                    self.material_count_dict[pickup_item] = 1
                            elif is_chinese(text):
                                pickup_item = text
                                if pickup_item in self.material_count_dict:
                                    self.material_count_dict[pickup_item] += 1
                                else:
                                    self.material_count_dict[pickup_item] = 1
                    break
            else:
                ability_active_times = 0
                retry_time -= 1
                if retry_time == 0:
                    break
            time.sleep(0.05)
            
        if len(self.material_count_dict) == 0:
            self.update_task_result(message="未采集到物品")
            return
        count_str_list = []
        for key, value in self.material_count_dict.items():
            count_str_list.append(f"{key}x{value}")
        res = ",".join(count_str_list)
        res = f"获得{res}"
        self.update_task_result(
            message=res,
            data=self.material_count_dict
        )
    
    
    def handle_finally(self):
        pass

if __name__ == "__main__":
    ability_manager.init_need_ability([ABILITY_NAME_STONE])
    task = PickupStoneTask(session_id="debug")
    task.task_run()
    print(task.task_result)
