import threading
import unittest
from unittest.mock import Mock, patch

from whimbox.common.cvars import current_stop_flag
from whimbox.common.energy_allocation import DEFAULT_ITEMS
from whimbox.task.daily_task import all_in_one_task as dragon
from whimbox.task.daily_task import bless_task, energy_count, monster_task, weekly_realm_task
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH, TaskResult
from whimbox.ui.ui_assets import (
    ButtonBlessHuanjingQuickPlay, ButtonHuanjingCancel, ButtonHuanjingConfirm,
)


class TrialEnergyTests(unittest.TestCase):
    def setUp(self):
        # 使用按钮模板代替游戏截图，所有输入均在交互层截断。
        itt = energy_count.itt
        self.enterContext(patch.object(itt, "capture", return_value=ButtonHuanjingConfirm.image))
        self.click = self.enterContext(patch.object(itt, "appear_then_click", return_value=True))
        self.ocr = self.enterContext(patch.object(energy_count.ocr, "get_all_texts"))
        self.enterContext(patch.object(itt, "delay"))
        self.enterContext(patch.object(itt, "wait_until_stable"))
        self.enterContext(patch.object(itt, "ocr_and_detect_posi", return_value={}))
        self.enterContext(patch("time.sleep"))

    def task(self, cls):
        task = object.__new__(cls)
        task.task_result = TaskResult()
        task.need_stop = Mock(return_value=False)
        task.log_to_gui = Mock()
        task.count = 1
        return task

    def test_top_up_instead_of_confirm_cancels_without_spending(self):
        self.ocr.return_value = "补充 活跃能量"
        for cls, step in [(monster_task.MonsterTask, "step3"), (bless_task.BlessTask, "step4")]:
            with self.subTest(task=cls.__name__):
                self.click.reset_mock()
                task = self.task(cls)
                self.assertEqual(getattr(task, step)(), STEP_NAME_FINISH)
                self.assertEqual([call.args[0] for call in self.click.call_args_list],
                                 [ButtonBlessHuanjingQuickPlay, ButtonHuanjingCancel])
                self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)
                self.assertIn("活跃能量不足", task.task_result.message)

    def test_top_up_after_confirm_is_detected_when_reward_does_not_appear(self):
        for module, cls, step in [(monster_task, monster_task.MonsterTask, "step4"),
                                  (bless_task, bless_task.BlessTask, "step5")]:
            with self.subTest(task=cls.__name__), patch.object(module, "skip_get_award", return_value=False):
                self.click.reset_mock()
                self.ocr.return_value = "补充活跃能量"
                task = self.task(cls)
                self.assertEqual(getattr(task, step)(), STEP_NAME_FINISH)
                self.click.assert_called_once_with(ButtonHuanjingCancel)
                self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)
                self.assertIn("活跃能量不足", task.task_result.message)

    def test_weekly_shortage_stops_remaining_targets(self):
        task = self.task(weekly_realm_task.WeeklyRealmTask)
        task.realm_target = ["卷卷", "奇格格达"]
        task.needed_completions = 2
        task.bless_sparkle_full = False
        self.ocr.side_effect = ["注入活跃能量", "补充活跃能量"]
        with (patch.object(weekly_realm_task, "scroll_find_click", return_value=True) as select,
              patch.object(weekly_realm_task.ui_control, "ensure_page"),
              patch.object(weekly_realm_task, "skip_get_award", return_value=False)):
            self.assertEqual(task.step3(), STEP_NAME_FINISH)
        self.assertEqual(select.call_count, 1)
        self.assertEqual([c.args[0] for c in self.click.call_args_list],
                         [ButtonBlessHuanjingQuickPlay, ButtonHuanjingConfirm, ButtonHuanjingCancel])
        self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)
        self.assertIn("活跃能量不足", task.task_result.message)

    def test_unrecognized_reward_failure_keeps_original_reason(self):
        self.ocr.return_value = ""
        task = self.task(monster_task.MonsterTask)
        with patch.object(monster_task, "skip_get_award", return_value=False):
            task.step4()
        self.click.assert_not_called()
        self.assertEqual(task.task_result.message, "领取魔物试炼幻境奖励失败")

    def test_missing_cancel_never_clicks_top_up(self):
        self.ocr.return_value = "补充活跃能量"
        self.click.side_effect = lambda button: button is ButtonBlessHuanjingQuickPlay
        task = self.task(monster_task.MonsterTask)
        self.assertEqual(task.step3(), STEP_NAME_FINISH)
        self.assertNotIn(ButtonHuanjingConfirm, [c.args[0] for c in self.click.call_args_list])
        self.assertIn("未能关闭", task.task_result.message)
        self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)

    def test_normal_claim_still_succeeds(self):
        self.ocr.return_value = "注入活跃能量"
        task = self.task(monster_task.MonsterTask)
        self.assertIsNone(task.step3())
        with patch.object(monster_task, "skip_get_award", return_value=True):
            self.assertIsNone(task.step4())
        self.assertEqual(task.task_result.message, "魔物试炼幻境完成")
        self.assertEqual([c.args[0] for c in self.click.call_args_list],
                         [ButtonBlessHuanjingQuickPlay, ButtonHuanjingConfirm])

    def test_one_dragon_continues_daily_wishes_after_failed_claim(self):
        # 走真实子任务的步骤调度和失败汇总，模拟注入后才出现补充按钮。
        self.addCleanup(current_stop_flag.reset, current_stop_flag.set(threading.Event()))
        self.ocr.side_effect = ["注入活跃能量", "补充活跃能量"]
        task = self.task(dragon.AllInOneTask)
        task.session_id = "test"
        task.energy_items = [item for item in DEFAULT_ITEMS if item["type"] in ("monster", "zhaoxi")]
        task.default_step_states = {}
        task.step_errors = {}
        task.bless_sparkle_full = False
        with (patch("whimbox.task.daily_task.double_activity.detect_active", return_value=[]),
              patch.object(monster_task.ui_control, "goto_page"),
              patch.object(monster_task, "select_trial_level", return_value=None),
              patch.object(monster_task.itt, "move_and_click"),
              patch.object(monster_task, "skip_get_award", return_value=False),
              patch.object(monster_task.MonsterTask, "log_to_gui", lambda *args, **kwargs: None),
              patch("whimbox.task.task_template.back_to_page_main"),
              patch.object(dragon.daily_task, "ZhaoxiTask") as wish):
            wish.return_value.task_run.return_value = TaskResult()
            task.step_energy_allocation()
        self.assertEqual([c.kwargs["reward_phase"] for c in wish.call_args_list], ["prepare", "claim"])
        self.assertEqual(task.default_step_states["step_energy_allocation"], dragon.STEP_RESULT_FAILED)
        self.assertEqual(task.default_step_states["step_zhaoxi"], dragon.STEP_RESULT_SUCCESS)
        self.assertIn("活跃能量不足", task.step_errors["体力分配 · 魔物试炼幻境（无畏心芒）"])
        self.assertEqual([c.args[0] for c in self.click.call_args_list],
                         [ButtonBlessHuanjingQuickPlay, ButtonHuanjingConfirm, ButtonHuanjingCancel])
