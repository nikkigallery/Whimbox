import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from whimbox.ability.cvar import ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW
from whimbox.action import snow
from whimbox.task.daily_task import all_in_one_task as dragon
from whimbox.task.navigation_task import auto_path_task as route
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_STOP, TaskResult


class PersistentAbilitiesTests(unittest.TestCase):
    def make_dragon(self, selected):
        task = object.__new__(dragon.AllInOneTask)
        task.session_id = "test"
        task.need_stop = Mock(return_value=False)
        task.change_account_enabled = False
        task.finish_actions = set()
        task.pre_custom_steps = task.post_custom_steps = []
        task.default_step_enabled = {}
        task.persistent_abilities = selected
        return task

    def test_configuration_and_hidden_step_order(self):
        task = self.make_dragon([])
        with patch.object(dragon.global_config, "get", return_value=["姜饼人套（幸福雪未融）", "扇套（化万相）", "未知"]):
            task.persistent_abilities = task._load_persistent_abilities()
        self.assertEqual(task.persistent_abilities, [ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW])
        task._rebuild_step_order()
        index = task.step_order.index("step_dig")
        self.assertEqual(task.step_order[index + 1:index + 3], ["step_enable_persistent_abilities", "step_home_task"])
        self.assertFalse(any("step_enable_persistent_abilities" in step for step in dragon.DEFAULT_STEP_CONFIG))
        task.persistent_abilities = []
        task._rebuild_step_order()
        self.assertNotIn("step_enable_persistent_abilities", task.step_order)

    def test_one_dragon_initializes_and_enables_selected_abilities(self):
        task = self.make_dragon([ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW])
        calls = Mock()
        calls.init.return_value = (True, "ready")
        calls.fan.return_value.task_run.return_value = TaskResult()
        calls.snow.return_value.task_run.return_value = TaskResult()
        with (patch.object(dragon.ui_control, "ensure_page", calls.ensure_page),
              patch.object(dragon.ability_manager, "init_need_ability", calls.init),
              patch.object(dragon, "MagnetTask", calls.fan),
              patch.object(dragon, "SnowTask", calls.snow)):
            task.step_enable_persistent_abilities()
            self.assertEqual(calls.mock_calls, [
                call.ensure_page(dragon.page_main), call.init(task.persistent_abilities),
                call.fan(session_id="test"), call.fan().task_run(),
                call.snow(session_id="test"), call.snow().task_run(),
            ])
            calls.reset_mock()
            calls.fan.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_STOP)
            task.step_enable_persistent_abilities()
            calls.snow.assert_not_called()

    def test_route_snow_action_runs_only_outside_test_mode(self):
        task = object.__new__(route.AutoPathTask)
        task.session_id = "test"
        task.path_points = [SimpleNamespace(id=0, action=route.ACTION_SNOW, position=[10, 20])]
        task.curr_target_point_id = 0
        task.curr_position = None
        task.path_info = SimpleNamespace(test_mode=False)
        task.offset = 2
        task.check_stuck = Mock(return_value=False)
        task._handle_loop_segment_end = Mock(return_value=False)
        task.stop_move = task.change_to_walk = task.clear_stuck = task.log_to_gui = Mock()
        self.assertEqual(task.get_need_ability_list(), [ABILITY_NAME_SNOW])
        with (patch.object(route.nikki_map, "get_position", return_value=[10, 20]),
              patch.object(route.time, "sleep"),
              patch.object(snow, "SnowTask") as ability):
            ability.return_value.task_run.return_value = TaskResult()
            self.assertTrue(task.inner_step_update_target())
            ability.assert_called_once_with(session_id="test")
            ability.return_value.task_run.assert_called_once()
            ability.reset_mock()
            task.path_info.test_mode = True
            self.assertTrue(task.inner_step_update_target())
            ability.assert_not_called()

    def test_snow_task_verifies_last_activation_attempt(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                task = object.__new__(snow.SnowTask)
                task.need_stop = Mock(return_value=False)
                task.update_task_result = Mock()
                with (patch.object(snow, "ability_manager") as manager,
                      patch.object(snow, "itt") as interaction,
                      patch.object(snow.time, "sleep")):
                    manager.is_snow = False
                    interaction.get_img_existence.side_effect = [False, True, False, True, confirmed]
                    task.step1()
                    self.assertEqual(manager.is_snow, confirmed)
                    if confirmed:
                        task.update_task_result.assert_called_once_with(message="姜饼人开启成功")
                    else:
                        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)
