import unittest
from unittest.mock import Mock, call, patch

from whimbox.task.daily_task import weekly_realm_task
from whimbox.task.daily_task.weekly_realm_task import WeeklyRealmTask
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH


class WeeklyRealmCountTests(unittest.TestCase):
    def test_invalid_ocr_is_retried(self):
        with (patch.object(weekly_realm_task.ui_control, "goto_page") as goto,
              patch.object(weekly_realm_task.itt, "delay"),
              patch.object(weekly_realm_task.itt, "ocr_single_line", side_effect=["", "V 1 ／ 3"]) as ocr):
            self.assertEqual(weekly_realm_task.read_weekly_realm_count(), (1, 3))
        goto.assert_called_once_with(weekly_realm_task.page_daily_task)
        self.assertEqual(ocr.call_count, 2)

    def test_rejects_impossible_counts(self):
        with (patch.object(weekly_realm_task.ui_control, "goto_page"),
              patch.object(weekly_realm_task.itt, "delay"),
              patch.object(weekly_realm_task.itt, "ocr_single_line", return_value="4/3")):
            with self.assertRaises(ValueError):
                weekly_realm_task.read_weekly_realm_count()

    def test_only_checks_total_before_trying_selected_targets(self):
        for selected, completed, expected in ((["卷卷"], 1, STEP_NAME_FINISH),
                                               (["卷卷", "奇格格达"], 1, None)):
            with self.subTest(selected=selected):
                task = object.__new__(WeeklyRealmTask)
                task.realm_target = selected
                task.log_to_gui = Mock()
                task.update_task_result = Mock()
                with patch.object(weekly_realm_task, "read_weekly_realm_count", return_value=(completed, 3)):
                    self.assertEqual(task.step1(), expected)


class WeeklyRealmOverflowTests(unittest.TestCase):
    def test_full_warning_stops_remaining_challenges_and_preserves_result(self):
        task = object.__new__(WeeklyRealmTask)
        task.realm_target = ["第一关", "第二关"]
        task.bless_sparkle_full = False
        task.need_stop = Mock(return_value=False)
        task.quick_challenge = Mock(return_value=False)
        task.update_task_result = Mock()

        def mark_full(_realm_name):
            task.bless_sparkle_full = True
            return False

        task.quick_challenge.side_effect = mark_full

        self.assertEqual(task.step3(), STEP_NAME_FINISH)
        task.quick_challenge.assert_called_once_with("第一关")
        task.update_task_result.assert_not_called()

    def test_challenge_failure_does_not_skip_later_targets(self):
        task = object.__new__(WeeklyRealmTask)
        task.realm_target = ["第一关", "第二关"]
        task.needed_completions = 1
        task.bless_sparkle_full = False
        task.need_stop = Mock(return_value=False)
        task.quick_challenge = Mock(return_value=False)
        task.update_task_result = Mock()

        with patch.object(weekly_realm_task.ui_control, "ensure_page"):
            self.assertEqual(task.step3(), STEP_NAME_FINISH)
        self.assertEqual(task.quick_challenge.call_args_list, [call("第一关"), call("第二关")])
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)

    def test_all_selected_targets_are_attempted_even_after_required_count(self):
        task = object.__new__(WeeklyRealmTask)
        task.realm_target = ["第一关", "第二关"]
        task.needed_completions = 1
        task.bless_sparkle_full = False
        task.need_stop = Mock(return_value=False)
        task.quick_challenge = Mock(side_effect=[True, False])
        task.update_task_result = Mock()

        self.assertIsNone(task.step3())
        self.assertEqual(task.quick_challenge.call_args_list, [call("第一关"), call("第二关")])
        task.update_task_result.assert_not_called()


if __name__ == "__main__":
    unittest.main()
