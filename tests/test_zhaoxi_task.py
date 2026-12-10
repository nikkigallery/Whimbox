import unittest
from unittest.mock import Mock, call, patch

from whimbox.task.daily_task import trial_selection, zhaoxi_task as zhaoxi
from whimbox.task.daily_task.zhaoxi_task import ZhaoxiTask
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_STOP, TaskResult, TaskTemplate


class TrialSelectionTest(unittest.TestCase):
    @patch.object(trial_selection, "scroll_find_click", side_effect=[False, True])
    def test_missing_level_tries_previous_in_same_step(self, find):
        task = Mock()
        task.need_stop.return_value = False
        self.assertIsNone(trial_selection.select_trial_level(task, "最新", ["次新 | 说明", "旧"]))
        self.assertEqual([c.args[1] for c in find.call_args_list], ["最新", "次新"])
        task.update_task_result.assert_not_called()

    @patch.object(trial_selection, "scroll_find_click", return_value=False)
    def test_exhaustion_is_not_a_retryable_error(self, find):
        task = Mock()
        task.need_stop.return_value = False
        self.assertEqual(trial_selection.select_trial_level(task, "最新", []), trial_selection.STEP_NAME_FINISH)
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)
        with self.assertRaises(RuntimeError):  # 普通体力计划不换关
            trial_selection.select_trial_level(task, "指定试炼", None)

    @patch.object(trial_selection, "scroll_find_click", return_value=False)
    def test_stop_during_search_does_not_select_another_level(self, find):
        task = Mock()
        task.need_stop.side_effect = [False, True]
        self.assertEqual(trial_selection.select_trial_level(task, "最新", ["旧"]), trial_selection.STEP_NAME_FINISH)
        find.assert_called_once()
        task.update_task_result.assert_not_called()


class QuickPlayRetryTest(unittest.TestCase):
    @patch.object(trial_selection, "scroll_find_click", side_effect=[False, True, True])
    def test_retry_starts_after_actual_selected_level(self, find):
        task = Mock(level_name="新", fallback_levels=["中", "旧 | 说明"])
        task.need_stop.return_value = False
        self.assertIsNone(trial_selection.select_trial_level(task, task.level_name, task.fallback_levels))
        self.assertEqual(task.level_name, "中")
        self.assertEqual(trial_selection.retry_missing_quick_play(task), "step2")
        self.assertIsNone(trial_selection.select_trial_level(task, task.level_name, task.fallback_levels))
        self.assertEqual(task.level_name, "旧")
        self.assertEqual(trial_selection.retry_missing_quick_play(task), trial_selection.STEP_NAME_FINISH)
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)
        self.assertEqual([c.args[1] for c in find.call_args_list], ["新", "中", "旧"])

    def test_fixed_level_retries_once_without_substituting(self):
        task = Mock(level_name="指定", fallback_levels=None)
        task.need_stop.return_value = False
        self.assertEqual(trial_selection.retry_missing_quick_play(task), "step2")
        self.assertEqual(task.level_name, "指定")
        self.assertEqual(trial_selection.retry_missing_quick_play(task), trial_selection.STEP_NAME_FINISH)
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)

    def test_stop_does_not_schedule_a_retry(self):
        task = Mock(level_name="新", fallback_levels=["旧"])
        task.need_stop.return_value = True
        self.assertEqual(trial_selection.retry_missing_quick_play(task), trial_selection.STEP_NAME_FINISH)
        self.assertEqual(task.fallback_levels, ["旧"])
        task.update_task_result.assert_not_called()


class ZhaoxiBlessSparkleTest(unittest.TestCase):
    def test_bless_full_state_is_preserved_in_final_result(self):
        task = object.__new__(ZhaoxiTask)
        task.bless_sparkle_full = False
        task.task_result = TaskResult(
            status=STATE_TYPE_FAILED,
            message="朝夕心愿未完成",
            data={"existing": True},
        )
        task._record_bless_result(
            TaskResult(data={"bless_sparkle_full": True})
        )

        with patch.object(TaskTemplate, "handle_finally"):
            task.handle_finally()

        self.assertTrue(task.bless_sparkle_full)
        self.assertEqual(
            task.task_result.data,
            {"existing": True, "bless_sparkle_full": True},
        )


class ZhaoxiEnergyAllocationTest(unittest.TestCase):
    def make_task(self, score, wishes, planned=()):
        task = object.__new__(ZhaoxiTask)
        task.session_id = "test"
        task.current_score = score
        task.need_cost_energy = 50
        task.unfinished_tasks = [{"task_name": name, "score": 200} for name in wishes]
        task.planned_realm_types = frozenset(planned)
        task.energy_allocation_mode = True
        task.bless_sparkle_full = False
        task.need_stop = Mock(return_value=False)
        task.log_to_gui = Mock()
        return task

    def test_enough_energy_and_planned_realm_avoid_extra_work(self):
        task = self.make_task(100, [zhaoxi.DAILY_TASK_JIHUA, zhaoxi.DAILY_TASK_PICKUP,
                                    zhaoxi.DAILY_TASK_COST_ENERGY, zhaoxi.DAILY_TASK_GET_BLESS], planned=["bless"])
        with (patch.object(zhaoxi.daily_task, "CheckEnergyTask") as check,
              patch.object(zhaoxi, "AutoPathTask") as pickup,
              patch.object(zhaoxi.daily_task, "BlessTask") as bless,
              patch.object(zhaoxi.daily_task, "JihuaTask") as material):
            check.return_value.task_run.return_value = TaskResult()
            task.step3()
        check.assert_called_once_with(session_id="test", need_cost_energy=50)
        pickup.assert_not_called()
        bless.assert_not_called()
        material.assert_not_called()
        self.assertEqual(task.current_score, 500)

    def test_insufficient_energy_does_not_count_and_ordinary_wish_prevents_fallback(self):
        task = self.make_task(300, [zhaoxi.DAILY_TASK_JIHUA, zhaoxi.DAILY_TASK_COST_ENERGY, zhaoxi.DAILY_TASK_PICKUP])
        with (patch.object(zhaoxi.daily_task, "CheckEnergyTask") as check,
              patch.object(zhaoxi, "AutoPathTask") as pickup,
              patch.object(zhaoxi.daily_task, "JihuaTask") as material):
            check.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
            pickup.return_value.task_run.return_value = TaskResult()
            task.step3()
        pickup.return_value.task_run.assert_called_once()
        material.assert_not_called()
        self.assertEqual(task.current_score, 500)

    def test_unplanned_realms_try_one_run_each_after_ordinary_wishes(self):
        task = self.make_task(100, [zhaoxi.DAILY_TASK_JIHUA, zhaoxi.DAILY_TASK_GET_BLESS,
                                    zhaoxi.DAILY_TASK_MONSTER, zhaoxi.DAILY_TASK_PICKUP])
        calls = Mock()
        calls.pickup.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
        calls.material.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
        calls.bless.return_value.task_run.return_value = TaskResult()
        calls.monster.return_value.task_run.return_value = TaskResult()
        with (patch.object(zhaoxi, "AutoPathTask", calls.pickup),
              patch.object(zhaoxi.daily_task, "JihuaTask", calls.material),
              patch.object(zhaoxi.daily_task, "BlessTask", calls.bless),
              patch.object(zhaoxi.daily_task, "MonsterTask", calls.monster),
              patch.object(zhaoxi, "energy_options", return_value={
                  "bless": ["旧祝福试炼", "最新祝福试炼"], "monster": ["旧魔物试炼", "最新魔物试炼"],
              })):
            task.step3()
        self.assertEqual(calls.mock_calls, [
            call.pickup(session_id="test", path_name="朝夕心愿_采集", excepted_num=5), call.pickup().task_run(),
            call.material(session_id="test", target_material="闪亮泡泡", cost_material=zhaoxi.DEFAULT_MATERIAL_COST, count=1),
            call.material().task_run(),
            call.bless(session_id="test", level_name="最新祝福试炼", count=1, fallback_levels=["旧祝福试炼"]), call.bless().task_run(),
            call.monster(session_id="test", level_name="最新魔物试炼", count=1, fallback_levels=["旧魔物试炼"]), call.monster().task_run(),
        ])
        self.assertEqual(task.current_score, 500)

    def test_claim_still_uses_real_game_score(self):
        task = self.make_task(500, [])
        task.reward_phase = "claim"
        task.update_task_result = Mock()
        with (patch.object(zhaoxi, "ui_control"), patch.object(zhaoxi, "itt"),
              patch.object(zhaoxi, "get_daily_score", return_value=400),
              patch.object(zhaoxi, "get_daily_reward") as reward):
            task.step5()
        reward.assert_called_once_with(zhaoxi.AreaZxxyRewards)
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)

    def test_preferred_trial_first_then_newest_without_duplicates(self):
        task = self.make_task(300, [zhaoxi.DAILY_TASK_GET_BLESS])
        with (patch.object(zhaoxi, "energy_options", return_value={"bless": ["旧", "指定", "最新"]}),
              patch.object(zhaoxi.global_config, "get", return_value="指定"),
              patch.object(zhaoxi.daily_task, "BlessTask") as trial):
            task._run_fallback_realm("bless")
        trial.assert_called_once_with(session_id="test", level_name="指定", count=1, fallback_levels=["最新", "旧"])

    def test_unplanned_realm_tries_older_trials_until_success(self):
        for realm, wish, class_name in (
            ("bless", zhaoxi.DAILY_TASK_GET_BLESS, "BlessTask"),
            ("monster", zhaoxi.DAILY_TASK_MONSTER, "MonsterTask"),
        ):
            with (self.subTest(realm=realm),
                  patch.object(zhaoxi, "energy_options", return_value={realm: ["最早", "可用", "次新", "最新"]}),
                  patch.object(zhaoxi.daily_task, class_name) as trial):
                task = self.make_task(300, [wish])
                trial.return_value.task_run.return_value = TaskResult()
                task.step3()
                trial.assert_called_once_with(session_id="test", level_name="最新", count=1,
                                              fallback_levels=["次新", "可用", "最早"])
                self.assertEqual(task.current_score, 500)
                self.assertEqual(task.done_task_names, [wish])

    def test_unplanned_realm_exhausts_candidates_without_awarding_score(self):
        task = self.make_task(300, [zhaoxi.DAILY_TASK_MONSTER])
        with (patch.object(zhaoxi, "energy_options", return_value={"monster": ["旧", "新"]}),
              patch.object(zhaoxi.daily_task, "MonsterTask") as trial):
            trial.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_FAILED)
            task.step3()
        self.assertEqual(trial.call_count, 1)
        self.assertEqual(task.current_score, 300)
        self.assertEqual(task.done_task_names, [])

    def test_bless_retry_stops_on_stop_or_full(self):
        for result, full in (
            (TaskResult(status=STATE_TYPE_STOP), False),
            (TaskResult(status=STATE_TYPE_FAILED, data={"bless_sparkle_full": True}), True),
        ):
            with (self.subTest(status=result.status),
                  patch.object(zhaoxi, "energy_options", return_value={"bless": ["旧", "新"]}),
                  patch.object(zhaoxi.daily_task, "BlessTask") as trial):
                task = self.make_task(300, [zhaoxi.DAILY_TASK_GET_BLESS])
                trial.return_value.task_run.return_value = result
                task.step3()
                trial.assert_called_once_with(session_id="test", level_name="新", count=1, fallback_levels=["旧"])
                self.assertEqual(task.bless_sparkle_full, full)
                self.assertEqual(task.current_score, 300)

    def test_unplanned_realms_set_to_skip_are_not_run(self):
        task = self.make_task(100, [
            zhaoxi.DAILY_TASK_JIHUA, zhaoxi.DAILY_TASK_GET_BLESS,
            zhaoxi.DAILY_TASK_MONSTER, zhaoxi.DAILY_TASK_PICKUP,
        ])
        with (patch.object(zhaoxi.global_config, "get", return_value="不做"),
              patch.object(zhaoxi, "AutoPathTask") as pickup,
              patch.object(zhaoxi.daily_task, "JihuaTask") as material,
              patch.object(zhaoxi.daily_task, "BlessTask") as bless,
              patch.object(zhaoxi.daily_task, "MonsterTask") as monster):
            pickup.return_value.task_run.return_value = TaskResult()
            task.step3()
        pickup.return_value.task_run.assert_called_once()
        material.assert_not_called()
        bless.assert_not_called()
        monster.assert_not_called()
        self.assertEqual(task.current_score, 300)
        self.assertEqual(task.done_task_names, [zhaoxi.DAILY_TASK_PICKUP])

    def test_planned_realm_still_counts_when_default_preference_is_skip(self):
        task = self.make_task(300, [zhaoxi.DAILY_TASK_GET_BLESS], planned=["bless"])
        with (patch.object(zhaoxi.global_config, "get", return_value="不做"),
              patch.object(zhaoxi.daily_task, "BlessTask") as bless):
            task.step3()
        bless.assert_not_called()
        self.assertEqual(task.current_score, 500)


if __name__ == "__main__":
    unittest.main()
