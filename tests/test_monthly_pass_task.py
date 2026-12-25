import unittest
from unittest.mock import Mock, patch

from whimbox.task.daily_task import monthly_pass_task as mp
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS, TaskResult


class MonthlyPassTaskTests(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(mp.MonthlyPassTask)
        self.task.task_result = TaskResult()
        self.task.need_stop = Mock(return_value=False)
        self.task.log_to_gui = Mock()

    def test_starts_on_travel_then_claims_paradise_multiple_times(self):
        click_targets = []

        def fake_wait_click(target, retry_time=3):
            click_targets.append(target)
            return target in (
                mp.TextMonthlyPassTab2,
                mp.ButtonMonthlyPassAward,
                mp.TextMonthlyPassTab1,
                mp.TextMonthlyToParadise,
                mp.TextParadiseTaskTab,
            )

        with (
            patch.object(self.task, "_detect_current_page", side_effect=["travel", "paradise"]),
            patch.object(mp, "wait_until_appear_then_click", side_effect=fake_wait_click),
            patch.object(mp, "scroll_find_click", side_effect=[True, True, False]) as sfc,
            patch.object(mp, "skip_get_award", return_value=True),
            patch.object(mp, "wait_until_appear", return_value=False),
            patch.object(mp, "itt"),
            patch.object(mp.time, "sleep"),
        ):
            self.task.step2()

        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "成功领取奇迹之旅与乐园构想奖励")
        self.assertEqual(sfc.call_count, 3)

    def test_starts_on_paradise_then_switches_to_travel_and_skips_intro(self):
        with (
            patch.object(self.task, "_detect_current_page", side_effect=["paradise", "travel"]),
            patch.object(self.task, "_skip_monthly_intro_if_needed") as skip_intro,
            patch.object(
                mp,
                "wait_until_appear_then_click",
                side_effect=lambda target, retry_time=3: target in (
                    mp.TextParadiseTaskTab,
                    mp.TextMonthlyToTravel,
                    mp.TextMonthlyPassTab2,
                    mp.ButtonMonthlyPassAward,
                    mp.TextMonthlyPassTab1,
                ),
            ),
            patch.object(mp, "scroll_find_click", return_value=False),
            patch.object(mp, "skip_get_award", return_value=True),
            patch.object(mp, "itt"),
            patch.object(mp.time, "sleep"),
        ):
            self.task.step2()

        skip_intro.assert_called_once_with()
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "成功领取奇迹之旅奖励")

    def test_paradise_unavailable_skips_gracefully_without_failing(self):
        with (
            patch.object(self.task, "_detect_current_page", return_value="travel"),
            patch.object(
                mp,
                "wait_until_appear_then_click",
                side_effect=lambda target, retry_time=3: target in (
                    mp.TextMonthlyPassTab2,
                    mp.TextMonthlyPassTab1,
                ),
            ),
            patch.object(mp, "itt"),
            patch.object(mp.time, "sleep"),
        ):
            self.task.step2()

        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "奇迹之旅无奖励可领取")
        self.task.log_to_gui.assert_any_call("乐园构想入口不可用，已跳过")

    def test_both_pages_have_no_rewards_reports_combined_empty_message(self):
        with (
            patch.object(self.task, "_detect_current_page", side_effect=["travel", "paradise"]),
            patch.object(
                mp,
                "wait_until_appear_then_click",
                side_effect=lambda target, retry_time=3: target in (
                    mp.TextMonthlyPassTab2,
                    mp.TextMonthlyPassTab1,
                    mp.TextMonthlyToParadise,
                    mp.TextParadiseTaskTab,
                ),
            ),
            patch.object(mp, "scroll_find_click", return_value=False),
            patch.object(mp, "itt"),
            patch.object(mp.time, "sleep"),
        ):
            self.task.step2()

        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "奇迹之旅与乐园构想均无奖励可领取")

    def test_unrecognized_page_marks_failed(self):
        with patch.object(self.task, "_detect_current_page", return_value=None):
            self.task.step2()
        self.assertEqual(self.task.task_result.status, STATE_TYPE_FAILED)

    def test_travel_task_without_popup_continues_to_treasure_and_paradise(self):
        with (
            patch.object(self.task, "_detect_current_page", side_effect=["travel", "paradise"]),
            patch.object(
                mp,
                "wait_until_appear_then_click",
                side_effect=lambda target, retry_time=3: target in (
                    mp.TextMonthlyPassTab2,
                    mp.ButtonMonthlyPassAward,
                    mp.TextMonthlyPassTab1,
                    mp.TextMonthlyToParadise,
                    mp.TextParadiseTaskTab,
                ),
            ),
            patch.object(mp, "scroll_find_click", side_effect=[True, False]),
            patch.object(mp, "skip_get_award", side_effect=[False, True]) as skip_award,
            patch.object(mp, "wait_until_appear", return_value=False),
            patch.object(mp, "itt"),
            patch.object(mp.time, "sleep"),
        ):
            self.task.step2()

        self.assertEqual(skip_award.call_count, 2)
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "成功领取奇迹之旅与乐园构想奖励")


if __name__ == "__main__":
    unittest.main()
