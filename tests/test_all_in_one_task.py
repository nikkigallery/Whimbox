import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from whimbox.common.energy_allocation import DEFAULT_ITEMS
from whimbox.task.daily_task import all_in_one_task as dragon
from whimbox.task.daily_task.all_in_one_task import (
    STEP_RESULT_FAILED,
    STEP_RESULT_SKIPPED,
    STEP_RESULT_SUCCESS,
    AllInOneTask,
)
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS, STEP_NAME_FINISH, TaskResult


class AllInOneTaskWeeklyShopTest(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(AllInOneTask)
        self.task.session_id = "test-session"
        self.task.change_account_enabled = False
        self.task.pre_custom_steps = self.task.post_custom_steps = []
        self.task.persistent_abilities = self.task.finish_actions = []
        self.task.log_to_gui = Mock()
        self.task._reset_account_result_state()

    def test_flow_option_defaults_off_and_enables_shop_before_dig(self):
        from whimbox.rpc_method_groups import _get_one_dragon_default_steps, _update_one_dragon_flow

        with (patch.object(dragon.global_config, "config", {}),
              patch.object(dragon.global_config, "save", return_value=True)):
            steps = _get_one_dragon_default_steps()
            self.assertEqual(steps[0], {
                "key": "step_weekly_shop", "label": "领取商城奖励（仅周一）", "enabled": False,
            })
            self.assertEqual(steps[1]["key"], "step_dig")
            self.task.default_step_enabled = self.task._load_default_step_enabled()
            self.task._rebuild_step_order()
            self.assertNotIn("step_weekly_shop", self.task.step_order)
            self.assertIn("step_dig", self.task.step_order)

            _update_one_dragon_flow(default_steps={"step_weekly_shop": True})
            self.assertTrue(_get_one_dragon_default_steps()[0]["enabled"])
            self.task.default_step_enabled = self.task._load_default_step_enabled()
            self.task._rebuild_step_order()
            dig_index = self.task.step_order.index("step_dig")
            self.assertEqual(self.task.step_order[dig_index - 1], "step_weekly_shop")
            self.assertEqual(self.task.step_order[dig_index + 1], "step_mail")
            self.assertEqual(self.task.step_order[dig_index + 2], "step_redeem_codes")

    def test_shop_runs_on_monday_and_records_result(self):
        with (patch.object(dragon, "date") as clock,
              patch.object(dragon, "WeeklyShopTask") as shop):
            clock.today.return_value = date(2026, 12, 7)
            shop.return_value.task_run.return_value = TaskResult()
            self.task.step_weekly_shop()

        shop.assert_called_once_with(session_id="test-session")
        shop.return_value.task_run.assert_called_once_with()
        self.assertEqual(self.task.default_step_states["step_weekly_shop"], STEP_RESULT_SUCCESS)

    def test_dashboard_records_shop_but_not_enabled_abilities(self):
        self.task._track_dashboard = True
        self.task._dashboard_account = "123456789"
        self.task.persistent_abilities = [dragon.ABILITY_NAME_SHAPESHIFTING, dragon.ABILITY_NAME_SNOW]
        self.task.need_stop = Mock(return_value=False)
        with (patch("whimbox.dashboard.record_step", return_value=True) as record,
              patch.object(dragon, "emit_event"),
              patch.object(dragon, "date") as clock,
              patch.object(dragon, "WeeklyShopTask") as shop,
              patch.object(dragon.ui_control, "ensure_page"),
              patch.object(dragon.ability_manager, "init_need_ability", return_value=(True, "")),
              patch.object(dragon, "MagnetTask") as fan, patch.object(dragon, "SnowTask") as snow):
            clock.today.return_value = date(2026, 12, 7)
            shop.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
            fan.return_value.task_run.return_value = snow.return_value.task_run.return_value = TaskResult()
            self.task.step_weekly_shop()
            self.task.step_enable_persistent_abilities()
        fan.return_value.task_run.assert_called_once_with()
        snow.return_value.task_run.assert_called_once_with()
        record.assert_called_once_with("123456789", "领取商城奖励", "failed")

    def test_identify_once_after_enter_or_switch_before_daily_steps(self):
        import numpy as np
        from whimbox.interaction.interaction_core import itt, ocr
        self.task.default_step_enabled = {}
        self.task.current_account = ""
        self.task.is_already_in_game = True
        for multi, entry in [(False, "step_enter_game"), (True, "step_change_account")]:
            self.task.change_account_enabled = multi
            self.task._rebuild_step_order()
            self.assertEqual(self.task.step_order[:3], ["step_start_game", entry, "step_identify_uid"])
        with (patch.object(itt, "capture", return_value=np.zeros((100, 300, 3))) as capture,
              patch.object(ocr, "get_all_texts", side_effect=["", "UID:12345678915", "UID 1234567896"] + ["UID:12345678"] * 5) as read,
              patch.object(dragon.logger, "info") as info,
              patch("time.sleep"),
              patch("whimbox.dashboard.record_step", return_value=False) as save):
            self.task._track_dashboard = True
            self.assertEqual(self.task.step_enter_game(), "step_identify_uid")
            self.task.step_identify_uid()
            self.task._record_dashboard_step("A", "success")
            self.task._record_dashboard_step("B", "failed")
            self.assertEqual(capture.call_count, 3)
            self.assertEqual(read.call_count, 3)
            self.assertEqual([call.args[0] for call in save.call_args_list], ["123456789"] * 2)
            self.task.step_identify_uid()
            self.assertEqual(self.task._dashboard_account, "local:未识别账号")
            info.assert_any_call("已识别游戏 UID：123456789")

    def test_switch_selects_the_login_reported_to_uid_step(self):
        from whimbox.task.common_task import change_account_task as switch
        for finished, expected in [([], "first"), (["first"], "second")]:
            with self.subTest(finished=finished):
                task = object.__new__(switch.ChangeAccountTask)
                task.account_list, task.finished_account_list = ["first", "second"], finished
                task.session_id = "test-session"
                task.need_stop = Mock(return_value=False)
                task.log_to_gui = task.update_task_result = Mock()
                task.get_account_box_dict = Mock(return_value={"second": [2]*4, "first": [1]*4})
                with (patch.object(switch, "itt"), patch.object(switch, "AreaLoginAccountList") as area,
                      patch.object(switch, "wait_until_appear_then_click", return_value=True),
                      patch.object(switch, "scroll_find_click", return_value=True),
                      patch.object(switch, "EnterGameTask") as enter, patch("time.sleep")):
                    enter.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_SUCCESS)
                    task.step_change_account()
                area.click.assert_called_once_with(target_box=([1]*4 if expected == "first" else [2]*4))
                self.assertEqual(task.update_task_result.call_args.kwargs["data"]["current_account"], expected)

    def test_shop_is_skipped_on_other_days(self):
        for day in (6, 8):
            with (self.subTest(day=day), patch.object(dragon, "date") as clock,
                  patch.object(dragon, "WeeklyShopTask") as shop):
                clock.today.return_value = date(2026, 12, day)
                self.task.step_weekly_shop()
            shop.assert_not_called()
            self.assertEqual(self.task.default_step_states["step_weekly_shop"], STEP_RESULT_SKIPPED)


class AllInOneTaskCloseTest(unittest.TestCase):
    def _make_task(self, finish_actions=None):
        task = object.__new__(AllInOneTask)
        task.session_id = "test-session"
        task.defer_finish_actions = None
        task.finish_actions = set(finish_actions or [])
        task.update_task_result = Mock()
        return task

    @patch("whimbox.task.daily_task.all_in_one_task.emit_event")
    @patch("whimbox.task.daily_task.all_in_one_task.CloseGameTask")
    def test_selected_finish_actions_close_game_and_request_app_quit(
        self, close_game_task, emit_event
    ):
        close_game_task.return_value.task_run.return_value = SimpleNamespace(
            status=STATE_TYPE_SUCCESS,
            message="",
        )
        task = self._make_task(["关闭游戏", "关闭奇想盒"])

        result = task.step_finish_actions()

        self.assertIsNone(result)
        emit_event.assert_called_once_with(
            "event.app.finish_actions",
            {
                "reason": "one_dragon_completed",
                "session_id": "test-session",
                "quit_app": True,
                "shutdown_computer": False,
            },
        )
        task.update_task_result.assert_not_called()

    @patch("whimbox.task.daily_task.all_in_one_task.emit_event")
    @patch("whimbox.task.daily_task.all_in_one_task.CloseGameTask")
    def test_close_game_failure_does_not_quit_app(
        self, close_game_task, emit_event
    ):
        close_game_task.return_value.task_run.return_value = SimpleNamespace(
            status=STATE_TYPE_FAILED,
            message="关闭失败",
        )
        task = self._make_task(["关闭游戏", "关闭奇想盒", "关机"])

        result = task.step_finish_actions()

        self.assertEqual(STEP_NAME_FINISH, result)
        emit_event.assert_not_called()
        task.update_task_result.assert_called_once_with(
            status=STATE_TYPE_FAILED,
            message="关闭失败",
        )

    @patch("whimbox.task.daily_task.all_in_one_task.emit_event")
    @patch("whimbox.task.daily_task.all_in_one_task.CloseGameTask")
    def test_shutdown_without_close_game_skips_close_task(
        self, close_game_task, emit_event
    ):
        task = self._make_task(["关机"])

        result = task.step_finish_actions()

        self.assertIsNone(result)
        close_game_task.assert_not_called()
        emit_event.assert_called_once_with(
            "event.app.finish_actions",
            {
                "reason": "one_dragon_completed",
                "session_id": "test-session",
                "quit_app": False,
                "shutdown_computer": True,
            },
        )


class AllInOneTaskBlessSparkleTest(unittest.TestCase):
    def _make_task(self):
        task = object.__new__(AllInOneTask)
        task.session_id = "test-session"
        task._reset_account_result_state()
        task.change_account_enabled = False
        task.need_stop = Mock(return_value=False)
        task.log_to_gui = Mock()
        task.update_task_result = Mock()
        return task

    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.ZhaoxiTask")
    def test_zhaoxi_full_state_is_recorded(self, zhaoxi_task):
        zhaoxi_task.return_value.task_run.side_effect = [
            TaskResult(data={"bless_sparkle_full": True}), TaskResult(),
        ]
        task = self._make_task()
        task.energy_items = [DEFAULT_ITEMS[2]]

        task.step_energy_allocation()

        self.assertTrue(task.bless_sparkle_full)
        self.assertEqual(task.default_step_states["step_energy_allocation"], STEP_RESULT_SKIPPED)

    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.WeeklyRealmTask")
    def test_weekly_realm_full_state_is_recorded(self, weekly_realm_task):
        weekly_realm_task.return_value.task_run.return_value = SimpleNamespace(
            status=STATE_TYPE_FAILED,
            data={"bless_sparkle_full": True},
        )
        task = self._make_task()
        task.energy_items = [DEFAULT_ITEMS[0]]

        task.step_energy_allocation()

        self.assertTrue(task.bless_sparkle_full)
        self.assertEqual(task.default_step_states["step_zhaoxi"], STEP_RESULT_SKIPPED)

    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.ZhaoxiTask")
    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.WeeklyRealmTask")
    def test_weekly_failure_does_not_mark_completed_zhaoxi_failed(self, weekly, zhaoxi):
        task = self._make_task()
        task.energy_items = [DEFAULT_ITEMS[0], DEFAULT_ITEMS[2]]
        weekly.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
        zhaoxi.return_value.task_run.side_effect = [TaskResult(status=STATE_TYPE_FAILED), TaskResult()]

        task.step_energy_allocation()
        task.step8()

        summary = task.update_task_result.call_args.kwargs
        self.assertIn("❌体力分配未完成：周本", summary["message"])
        self.assertIn("✅朝夕心愿已完成", summary["message"])
        self.assertEqual(summary["data"]["default_steps"]["step_zhaoxi"], STEP_RESULT_SUCCESS)

    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.ZhaoxiTask")
    @patch("whimbox.task.daily_task.all_in_one_task.daily_task.WeeklyRealmTask")
    def test_zhaoxi_failure_does_not_mark_completed_energy_failed(self, weekly, zhaoxi):
        task = self._make_task()
        task.energy_items = [DEFAULT_ITEMS[0], DEFAULT_ITEMS[2]]
        weekly.return_value.task_run.return_value = TaskResult()
        zhaoxi.return_value.task_run.side_effect = [TaskResult(), TaskResult(status=STATE_TYPE_FAILED)]

        task.step_energy_allocation()
        task.step8()

        message = task.update_task_result.call_args.kwargs["message"]
        self.assertIn("✅体力分配已完成", message)
        self.assertIn("❌朝夕心愿未完成", message)

    def test_single_account_summary_contains_full_warning(self):
        task = self._make_task()
        task.bless_sparkle_full = True

        task.step8()

        call = task.update_task_result.call_args
        self.assertIn(
            "❗祝福闪光已满，请及时清理，避免无法继续获取❗",
            call.kwargs["message"],
        )
        self.assertTrue(call.kwargs["data"]["bless_sparkle_full"])

    def test_multi_account_summary_contains_full_warning(self):
        task = self._make_task()

        lines = task._format_account_summary_lines(
            {
                "account_name": "测试账号",
                "default_steps": {},
                "bless_sparkle_full": True,
            }
        )

        self.assertIn(
            "❗祝福闪光已满，请及时清理，避免无法继续获取❗",
            lines,
        )

    def test_account_snapshot_retains_and_resets_full_state(self):
        task = self._make_task()
        task.current_account = "测试账号"
        task.account_results = []
        task.bless_sparkle_full = True
        task.default_step_states["step_energy_allocation"] = STEP_RESULT_FAILED
        task.default_step_states["step_zhaoxi"] = STEP_RESULT_SUCCESS
        task.energy_failed_items.append("周本")

        task._snapshot_current_account_result()

        self.assertTrue(task.account_results[0]["bless_sparkle_full"])
        self.assertFalse(task.bless_sparkle_full)
        lines = task._format_account_summary_lines(task.account_results[0])
        self.assertIn("❌体力分配未完成：周本", lines)
        self.assertIn("✅朝夕心愿已完成", lines)
        self.assertEqual(task.energy_failed_items, [])
        self.assertEqual(task.default_step_states["step_zhaoxi"], STEP_RESULT_SKIPPED)

    def test_energy_allocation_records_each_item_in_order_with_failure_reasons(self):
        task = self._make_task()
        task._track_dashboard = True
        task._dashboard_account = "123456789"
        task.need_stop = Mock(return_value=False)
        task.energy_items = [
            {"id": "1", "enabled": True, "type": "weekly", "target": ["心之突破"], "count": 1},
            {"id": "2", "enabled": True, "type": "bless", "target": "幽灵列车", "count": 1},
            {"id": "3", "enabled": True, "type": "material", "target": "噗灵", "count": "remaining"},
        ]

        with (
            patch("whimbox.dashboard.record_step", return_value=True) as record,
            patch.object(dragon, "emit_event"),
            patch.object(dragon, "realm_preferences", return_value={"double_priority": False}),
            patch.object(
                dragon,
                "iter_energy_steps",
                return_value=[(item, False) for item in task.energy_items],
            ),
            patch.object(dragon.daily_task, "WeeklyRealmTask") as weekly_cls,
            patch.object(dragon.daily_task, "BlessTask") as bless_cls,
            patch.object(dragon.daily_task, "JihuaTask") as jihua_cls,
        ):
            weekly_cls.return_value.task_run.return_value = TaskResult(
                status=STATE_TYPE_FAILED, message="本周次数已用完"
            )
            bless_cls.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_SUCCESS)
            jihua_cls.return_value.task_run.return_value = TaskResult(
                status=STATE_TYPE_FAILED, message="能量不足"
            )
            task.step_energy_allocation()

        self.assertEqual(
            [call.args for call in record.call_args_list],
            [
                ("123456789", "体力分配 · 周本（心之突破）", "failed", "本周次数已用完"),
                ("123456789", "体力分配 · 祝福闪光幻境（幽灵列车 · 1次）", "success"),
                ("123456789", "体力分配 · 素材激化幻境（噗灵 · 消耗剩余）", "failed", "能量不足"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
