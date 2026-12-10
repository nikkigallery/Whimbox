"""
检查并领取朝夕心愿
"""

from whimbox.task.task_template import *
from whimbox.ui.ui import ui_control
from whimbox.ui.page_assets import *
from whimbox.interaction.interaction_core import itt
import time
from whimbox.common.utils.ui_utils import *
from whimbox.task.daily_task.cvar import *
from whimbox.common.logger import logger
from whimbox.common.energy_allocation import DEFAULT_MATERIAL_COST, SKIP_REALM_OPTION, energy_options, DEFAULT_LEVELS
from whimbox.task.navigation_task.auto_path_task import AutoPathTask
from whimbox.task.photo_task.daily_photo_task import DailyPhotoTask
from whimbox.task import daily_task


WISH_REALM_TYPES = {
    DAILY_TASK_JIHUA: "material",
    DAILY_TASK_GET_BLESS: "bless",
    DAILY_TASK_MONSTER: "monster",
}


zxxy_task_info_list = [
    {
        "key_words": ["150点活跃能量"],
        "score": 200,
        "priority": 5,
        "task_name": DAILY_TASK_COST_ENERGY
    },
    {
        "key_words": ["素材激化幻境"],
        "score": 200,
        "priority": 5,
        "task_name": DAILY_TASK_JIHUA
    },
    {
        "key_words": ["幻境", "祝福闪光"],
        "score": 200,
        "priority": 5,
        "task_name": DAILY_TASK_GET_BLESS
    },
    {
        "key_words": ["魔物试炼"],
        "score": 200,
        "priority": 5,
        "task_name": DAILY_TASK_MONSTER
    },
    {
        "key_words": ["植物"],
        "score": 200,
        "priority": 4,
        "task_name": DAILY_TASK_PICKUP
    },
    {
        "key_words": ["昆虫"],
        "score": 200,
        "priority": 3,
        "task_name": DAILY_TASK_CATCH_INSECT
    },
    {
        "key_words": ["魔气怪"],
        "score": 200,
        "priority": 2,
        "task_name": DAILY_TASK_FIGHT
    },
    {
        "key_words": ["小游戏"],
        "score": 200,
        "priority": 0,
        "task_name": DAILY_TASK_MINIGAME
    },
    {
        "key_words": ["照片"],
        "score": 100,
        "priority": 5,
        "task_name": DAILY_TASK_TAKE_PHOTO
    },
    {
        "key_words": ["挖掘"],
        "score": 100,
        "priority": 0,
        "task_name": DAILY_TASK_DIG
    },
    {
        "key_words": ["升级", "祝福闪光"],
        "score": 100,
        "priority": 0,
        "task_name": DAILY_TASK_UPGRADE_BLESSED
    },
    {
        "key_words": ["制作"],
        "score": 100,
        "priority": 0,
        "task_name": DAILY_TASK_MAKE_CLOTHES
    },
]


class ZhaoxiTask(TaskTemplate):
    def __init__(self, session_id, energy_allocation_mode=False, reward_phase="all", *, planned_realm_types=()):
        super().__init__(session_id=session_id, name="zhaoxi_task")
        self.energy_allocation_mode = energy_allocation_mode
        self.reward_phase = reward_phase
        self.planned_realm_types = frozenset(planned_realm_types)
        self.current_score = 0
        self.need_cost_energy = 0
        self.done_task_names = []
        self.bless_sparkle_full = False

    def _record_bless_result(self, task_result):
        result_data = (
            task_result.data
            if isinstance(getattr(task_result, "data", None), dict)
            else {}
        )
        if result_data.get("bless_sparkle_full"):
            self.bless_sparkle_full = True

    @register_step("检查朝夕心愿完成情况")
    def step1(self):
        if self.reward_phase == "claim":
            return "step5"
        ui_control.goto_page(page_zxxy)
        itt.delay(1, comment="等待页面稳定")
        itt.wait_until_stable(threshold=0.99)
        try:
            self.current_score = get_daily_score(AreaZxxyScore)
        except:
            self.current_score = 0
        if self.current_score == 500:
            if self.reward_phase == "prepare":
                return "step6"
            return "step5" if self.energy_allocation_mode else "step4"
        else:
            self.log_to_gui(f"朝夕心愿完成度：{self.current_score}/500")
            return

    @register_step("查看朝夕心愿具体任务")
    def step2(self):
        def check_task(click_pos):
            itt.move_and_click(click_pos, anchor=ANCHOR_CENTER)
            time.sleep(0.5)
            if not itt.get_img_existence(IconZxxyTaskFinished):
                task_text = itt.ocr_single_line(AreaZxxyTaskText)
                logger.info(f"任务文本：{task_text}")
                for task_info in zxxy_task_info_list:
                    is_match = True
                    for key_word in task_info["key_words"]:
                        if key_word not in task_text:
                            is_match = False
                            break
                    if is_match:
                        return task_info, task_text
                return None, None
            else:
                return None, None

        # 获得未完成任务列表
        self.unfinished_tasks = []
        for click_pos in DAILY_TASK_CENTERS:
            if self.need_stop():
                break
            unfinished_task, task_text = check_task(click_pos)
            if unfinished_task == None:
                continue
            else:
                if unfinished_task['task_name'] == DAILY_TASK_COST_ENERGY:
                    index1 = task_text.rfind("消耗") + 2
                    index2 = task_text.rfind("点活跃能量")
                    energy_text = task_text[index1 : index2]
                    try:
                        used_energy = int(energy_text.split("/")[0])
                        total_energy = int(energy_text.split("/")[1])
                        self.need_cost_energy = total_energy - used_energy
                    except:
                        self.need_cost_energy = 150
                    self.log_to_gui(f"未完成任务：{unfinished_task['task_name']}{self.need_cost_energy}点")
                else:
                    self.log_to_gui(f"未完成任务：{unfinished_task['task_name']}")
                self.unfinished_tasks.append(unfinished_task)
        
        # 根据优先级和分数排序
        self.unfinished_tasks.sort(
            key=lambda x: (x['priority'], x['score']),
            reverse=True
        )
        back_to_page_main()

    def _energy_allocation_wish_order(self, wish):
        task_name = wish["task_name"]
        realm = WISH_REALM_TYPES.get(task_name)
        if task_name == DAILY_TASK_COST_ENERGY or realm in self.planned_realm_types:
            return 0  # 先计入预计由体力分配完成的分数。
        return 2 if realm is not None else 1  # 普通心愿优先，缺少的幻境最后才补。

    def _configured_realm_preference(self, realm):
        if realm == "material":
            return global_config.get("OneDragonEnergyAllocation", "material_cost", DEFAULT_MATERIAL_COST)
        return global_config.get("OneDragonEnergyAllocation", "default_" + realm, DEFAULT_LEVELS[realm])

    def _is_fallback_realm_skipped(self, realm):
        return self._configured_realm_preference(realm) == SKIP_REALM_OPTION

    def _run_fallback_realm(self, realm):
        configured = self._configured_realm_preference(realm)
        if configured == SKIP_REALM_OPTION:
            return None
        if realm == "material":
            self.log_to_gui("补做朝夕心愿：素材激化幻境，兑换闪亮泡泡 1次")
            return daily_task.JihuaTask(
                session_id=self.session_id, target_material="闪亮泡泡",
                cost_material=configured, count=1,
            ).task_run()

        task_class = daily_task.BlessTask if realm == "bless" else daily_task.MonsterTask
        if self.need_stop():
            return TaskResult(status=STATE_TYPE_STOP)
        levels = energy_options()[realm][::-1]
        if configured in levels:
            levels.remove(configured)
            levels.insert(0, configured)
        if not levels:
            return None
        self.log_to_gui(f"补做朝夕心愿：从{levels[0]}开始查找，挑战 1次")
        return task_class(session_id=self.session_id, level_name=levels[0], count=1,
                          fallback_levels=levels[1:]).task_run()

    @register_step("开始做朝夕心愿任务")
    def step3(self):
        task_factories = {
            DAILY_TASK_COST_ENERGY: lambda: daily_task.CheckEnergyTask(
                session_id=self.session_id,
                need_cost_energy=self.need_cost_energy,
            ),
            DAILY_TASK_PICKUP: lambda: AutoPathTask(
                session_id=self.session_id,
                path_name="朝夕心愿_采集",
                excepted_num=5,
            ),
            DAILY_TASK_CATCH_INSECT: lambda: AutoPathTask(
                session_id=self.session_id,
                path_name="朝夕心愿_捕虫",
                excepted_num=3,
            ),
            DAILY_TASK_FIGHT: lambda: AutoPathTask(
                session_id=self.session_id,
                path_name="朝夕心愿_战斗",
            ),
            DAILY_TASK_GET_BLESS: lambda: daily_task.BlessTask(session_id=self.session_id),
            DAILY_TASK_JIHUA: lambda: daily_task.JihuaTask(session_id=self.session_id),
            DAILY_TASK_MONSTER: lambda: daily_task.MonsterTask(session_id=self.session_id),
            DAILY_TASK_TAKE_PHOTO: lambda: DailyPhotoTask(session_id=self.session_id),
        }
        self.done_task_names = []
        wishes = self.unfinished_tasks
        if self.energy_allocation_mode:
            wishes = sorted(wishes, key=self._energy_allocation_wish_order)
        for wish in wishes:
            if self.current_score >= 500 or self.need_stop():
                break
            task_name = wish["task_name"]
            realm = WISH_REALM_TYPES.get(task_name)
            if self.energy_allocation_mode and realm is not None:
                if realm in self.planned_realm_types:
                    self.log_to_gui(f"体力分配已安排「{task_name}」，先计入预计分数")
                    self.current_score += wish["score"]
                    continue
                if self._is_fallback_realm_skipped(realm):
                    self.log_to_gui(f"「{task_name}」已设置不做，跳过补做")
                    continue
                result = self._run_fallback_realm(realm)
                if result is None:
                    self.log_to_gui(f"「{task_name}」没有可选试炼，跳过补做", is_error=True)
                    continue
            elif task_name in task_factories:
                if (not self.energy_allocation_mode and task_name == DAILY_TASK_COST_ENERGY
                        and global_config.get("OneDragon", "energy_cost") == "不消耗剩余体力"):
                    continue
                result = task_factories[task_name]().task_run()
            else:
                self.log_to_gui(f"暂不支持任务\"{task_name}\"，继续其他任务", is_error=True)
                continue

            if task_name == DAILY_TASK_GET_BLESS:
                self._record_bless_result(result)
            if result.status == STATE_TYPE_STOP:
                return
            if result.status == STATE_TYPE_SUCCESS:
                self.current_score += wish["score"]
                self.done_task_names.append(task_name)
                if self.energy_allocation_mode and task_name == DAILY_TASK_COST_ENERGY:
                    self.log_to_gui("剩余体力充足，先计入消耗活跃能量心愿的预计分数")
            else:
                self.log_to_gui(f"任务\"{task_name}\"失败，继续其他任务", is_error=True)
    
    @register_step("消耗剩余体力")
    def step4(self):
        if self.energy_allocation_mode:
            self.log_to_gui("体力由一条龙体力分配流程统一管理")
            return "step6" if self.reward_phase == "prepare" else None
        energy_cost = global_config.get("OneDragon", "energy_cost")
        if energy_cost == "不消耗剩余体力":
            self.log_to_gui("已设置不消耗剩余体力，跳过")
        elif energy_cost == "素材激化幻境":
            if DAILY_TASK_JIHUA not in self.done_task_names:
                task = daily_task.JihuaTask(session_id=self.session_id)
                task.task_run()
            else:
                self.log_to_gui("体力在做日常时以消耗，跳过")
        elif energy_cost == "祝福闪光幻境":
            if DAILY_TASK_GET_BLESS not in self.done_task_names:
                task = daily_task.BlessTask(session_id=self.session_id)
                task_result = task.task_run()
                self._record_bless_result(task_result)
            else:
                self.log_to_gui("体力在做日常时以消耗，跳过")
        elif energy_cost == "魔物试炼幻境":
            if DAILY_TASK_MONSTER not in self.done_task_names:
                task = daily_task.MonsterTask(session_id=self.session_id)
                task.task_run()
            else:
                self.log_to_gui("体力在做日常时以消耗，跳过")
        else:
            self.log_to_gui("未配置默认消耗体力方式", is_error=True)


    @register_step("领取朝夕心愿奖励")
    def step5(self):
        ui_control.goto_page(page_zxxy)
        itt.delay(1, comment="等待页面稳定")
        itt.wait_until_stable(threshold=0.99)
        score = get_daily_score(AreaZxxyScore)
        self.current_score = score
        self.log_to_gui(f"朝夕心愿最终完成度：{score}/500")
        if score != 500:
            self.update_task_result(status=STATE_TYPE_FAILED, message="朝夕心愿未完成")
        else:
            self.update_task_result(message="朝夕心愿已完成")
        ui_control.goto_page(page_zxxy)
        itt.delay(1, comment="等待页面稳定")
        itt.wait_until_stable(threshold=0.99)
        get_daily_reward(AreaZxxyRewards)


    @register_step("退出朝夕心愿")
    def step6(self):
        ui_control.goto_page(page_main)

    def handle_finally(self):
        result_data = (
            dict(self.task_result.data)
            if isinstance(self.task_result.data, dict)
            else {}
        )
        result_data["bless_sparkle_full"] = self.bless_sparkle_full
        self.task_result.data = result_data
        super().handle_finally()
    

if __name__ == "__main__":
    zhaoxi_task = ZhaoxiTask(session_id="debug", energy_allocation_mode=True)
    # zhaoxi_task.task_run()
    # print(zhaoxi_task.task_result)
    zhaoxi_task.step1()
    zhaoxi_task.step2()
    
    # realm = 'monster'
    # levels = energy_options()[realm][::-1]
    # daily_task.MonsterTask(session_id="debug", level_name=levels[0], count=1,
    #                     fallback_levels=levels[1:]).task_run()