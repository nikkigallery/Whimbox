import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from whimbox.common.energy_allocation import DEFAULT_ITEMS
from whimbox.task.daily_task.all_in_one_task import (
    STEP_RESULT_FAILED,
    STEP_RESULT_SKIPPED,
    STEP_RESULT_SUCCESS,
    AllInOneTask,
)
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS, STEP_NAME_FINISH, TaskResult


class AllInOneTaskCloseTest(unittest.TestCase):
    def _make_task(self, finish_actions=None):
        task = object.__new__(AllInOneTask)
        task.session_id = "test-session"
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


if __name__ == "__main__":
    unittest.main()
