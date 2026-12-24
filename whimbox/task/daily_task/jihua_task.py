"""
激化素材幻境
"""

from whimbox.task.task_template import *
from whimbox.ui.ui import ui_control
from whimbox.ui.page_assets import *
from whimbox.interaction.interaction_core import itt
import time
from whimbox.ui.material_icon_assets import material_icon_dict
from whimbox.common.utils.ui_utils import *
from whimbox.common.cvars import DEBUG_MODE
from whimbox.common.keybind import keybind
from whimbox.task.daily_task.energy_count import select_energy_count
from whimbox.common.energy_allocation import DEFAULT_MATERIAL_COST, SKIP_REALM_OPTION, normalize_material_cost

target_material_list = ["噗灵", "丝线", "闪亮泡泡"]

AreaJihuaNumOrQualityChooseButton = Area(bounds=(86, 989, 228, 1036), anchor=ANCHOR_BOTTOM_LEFT)
AreaJihuaNumOrQualityChooseList = Area(bounds=(88, 876, 179, 980), anchor=ANCHOR_BOTTOM_LEFT)

class JihuaTask(TaskTemplate):
    def __init__(self, session_id, target_material=None, cost_material=None, count=None, keep_page=False):
        super().__init__(session_id=session_id, name="jihua_task")
        if target_material:
            self.target_material = target_material
        else:
            self.target_material = global_config.get("OneDragon", "jihua_target")
        self.count = count
        self.keep_page = keep_page
        configured_cost = cost_material or global_config.get(
            "OneDragonEnergyAllocation", "material_cost", DEFAULT_MATERIAL_COST
        )
        try:
            self.cost_material = normalize_material_cost(configured_cost)
        except ValueError:
            logger.warning(f"激化消耗材料配置无效，恢复默认值: {configured_cost}")
            self.cost_material = DEFAULT_MATERIAL_COST
        if self.cost_material == SKIP_REALM_OPTION:
            logger.info(f"默认激化消耗材料设为{SKIP_REALM_OPTION}，本次素材激化改用{DEFAULT_MATERIAL_COST}")
            self.cost_material = DEFAULT_MATERIAL_COST

    @register_step("正在前往素材激化幻境")
    def step1(self):
        if self.target_material == '不做素材激化幻境':
            self.update_task_result(status=STATE_TYPE_FAILED, message="已设置不做素材激化幻境，跳过")
            return STEP_NAME_FINISH
        ui_control.goto_page(page_huanjing_jihua)


    @register_step("继续前往素材激化幻境")
    def step2(self):
        if not wait_until_appear_then_click(ButtonJihuaInnerGo):
            raise Exception("未找到素材激化幻境入口")


    @register_step("正在前往激化台")
    def step3(self):
        itt.delay(2, comment="稍等片刻，等待进入幻境加载界面")
        itt.wait_until_stable(threshold=0.97, timeout=2)
        ui_control.ui_additional()
        logger.info("加载结束，已进入幻境")

        if not wait_until_appear(IconPageMainFeature, retry_time=10):
            raise Exception("未进入素材激化幻境")
        
        retry_time = 3
        while not self.need_stop() and retry_time > 0:
            itt.key_down(keybind.KEYBIND_FORWARD)
            time.sleep(0.8)
            itt.key_up(keybind.KEYBIND_FORWARD)
            time.sleep(2) # 等待弹出按钮
            if itt.get_text_existence(TextJihuatai):
                itt.key_press(keybind.KEYBIND_INTERACTION)
                return
            retry_time -= 1
        else:
            raise Exception("未找到素材激化台")


    @register_step("选择兑换产物")
    def step4(self):
        itt.wait_until_stable()
        if ui_control.verify_page(page_main):
            raise Exception("未进入素材激化兑换界面")
        if self.target_material not in target_material_list:
            raise Exception(f"不支持兑换激化产物{self.target_material}")
        if not scroll_find_click(AreaJihuaTargetSelect, self.target_material, need_scroll=False):
            raise Exception(f"未找到激化产物{self.target_material}")
        itt.wait_until_stable()


    @register_step("选择激化素材")
    def step5(self):
        # 消耗数量最多的材料
        if self.cost_material == DEFAULT_MATERIAL_COST:
            AreaJihuaNumOrQualityChooseButton.click()
            itt.wait_until_stable()
            if scroll_find_click(AreaJihuaNumOrQualityChooseList, "数量", need_scroll=False):
                itt.wait_until_stable()
                if not wait_until_appear_then_click(ButtonJihuaSort):
                    self.update_task_result(status=STATE_TYPE_FAILED, message="未找到激化材料排序按钮")
                    return "step9"
                itt.wait_until_stable()
                AreaJihuaFirstMaterial.click()
                return
            else:
                self.update_task_result(status=STATE_TYPE_FAILED, message="未找到数量/品质选择按钮")
                return "step9"

        # 指定材料只选择这一种，不再尝试备选材料。
        material_info = material_icon_dict.get(self.cost_material)
        if material_info is None or not material_info["jihua"]:
            self.update_task_result(status=STATE_TYPE_FAILED, message=f"不支持使用{self.cost_material}激化")
            return "step9"
        if not scroll_find_click(AreaJihuaCostSelect, material_info["icon"], threshold=0.70, scale=0.5):
            self.update_task_result(status=STATE_TYPE_FAILED, message=f"未找到激化消耗材料{self.cost_material}")
            return "step9"


    @register_step("选择激化素材数量")
    def step6(self):
        # 如果当前幻境就是默认消耗体力的幻境，就把次数调到最大
        default_energy_cost = global_config.get("OneDragon", "energy_cost")
        if self.count is not None:
            select_energy_count(self.count, material=True)
        elif default_energy_cost == "素材激化幻境":
            self.log_to_gui("已允许消耗所有活跃能量！")
            if not DEBUG_MODE:
                wait_until_appear_then_click(ButtonJihuaNumMax)
                time.sleep(0.25)
            else:
                self.log_to_gui("debug下，不消耗所有能量，为了能多测几次")
        if wait_until_appear_then_click(ButtonJihuaNumConfirm):
            return
        raise Exception("未弹出素材数量选择框")


    @register_step("确认开始激化")
    def step7(self):
        if not wait_until_appear_then_click(ButtonJihuaFinallyConfirm):
            self.update_task_result(status=STATE_TYPE_FAILED, message="体力不够了，无法激化")
            return "step9"
        

    @register_step("等待激化完成")
    def step8(self):
        if wait_until_appear(IconSkip, retry_time=10):
            itt.delay(0.5, comment="以防万一，这里也加个延迟")
            itt.key_press(keybind.KEYBIND_INTERACTION)
        if skip_get_award():
            self.update_task_result(message="激化完成")
            return
        self.update_task_result(status=STATE_TYPE_FAILED, message="领取激化奖励失败")
        return

    @register_step("退出激化幻境")
    def step9(self):
        if not self.keep_page:
            back_to_page_main()



if __name__ == "__main__":
    jihua_task = JihuaTask(session_id="debug")
    result = jihua_task.task_run()
    print(result)

