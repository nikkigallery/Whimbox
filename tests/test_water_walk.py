import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from whimbox.ability.cvar import ABILITY_NAME_SYLVAN_GLOW, ABILITY_NAME_WATER_WALK
from whimbox.action import sylvan_glow, water_walk
from whimbox.task.navigation_task import auto_path_task as route
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS, TaskResult
from whimbox.ui.ui_assets import IconAbilityWaterWalk, IconAbilityWaterWalkQuit


class WaterWalkTests(unittest.TestCase):
    def _make_task(self, cls):
        task = object.__new__(cls)
        task.need_stop = Mock(return_value=False)
        task.update_task_result = Mock()
        return task

    def test_start_skips_when_already_active(self):
        task = self._make_task(water_walk.WaterWalkStartTask)
        with (patch.object(water_walk, "ability_manager") as manager,
              patch.object(water_walk, "itt") as interaction):
            manager.check_current_ability.side_effect = lambda icon, **_k: icon is IconAbilityWaterWalkQuit
            task.step1()
            manager.change_ability.assert_not_called()
            interaction.right_click.assert_not_called()
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_SUCCESS)

    def test_start_clicks_and_waits_for_quit_icon(self):
        task = self._make_task(water_walk.WaterWalkStartTask)
        fake_now = [0.0]

        def monotonic():
            return fake_now[0]

        def sleep(dt):
            fake_now[0] += dt

        def check_ability(icon, **_kwargs):
            if icon is IconAbilityWaterWalkQuit:
                return fake_now[0] >= 4.8
            if icon is IconAbilityWaterWalk:
                return fake_now[0] < 4.8
            return False

        with (patch.object(water_walk, "ability_manager") as manager,
              patch.object(water_walk, "itt") as interaction,
              patch.object(water_walk.time, "monotonic", side_effect=monotonic),
              patch.object(water_walk.time, "sleep", side_effect=sleep)):
            manager.change_ability.return_value = True
            manager.check_current_ability.side_effect = check_ability
            task.step1()
            interaction.right_click.assert_called_once()
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_SUCCESS)

    def test_end_clicks_and_waits_for_water_walk_icon(self):
        task = self._make_task(water_walk.WaterWalkEndTask)
        fake_now = [0.0]

        def monotonic():
            return fake_now[0]

        def sleep(dt):
            fake_now[0] += dt

        def check_ability(icon, **_kwargs):
            if icon is IconAbilityWaterWalkQuit:
                return fake_now[0] < 3.0
            if icon is IconAbilityWaterWalk:
                return fake_now[0] >= 3.0
            return False

        with (patch.object(water_walk, "ability_manager") as manager,
              patch.object(water_walk, "itt") as interaction,
              patch.object(water_walk.time, "monotonic", side_effect=monotonic),
              patch.object(water_walk.time, "sleep", side_effect=sleep)):
            manager.check_current_ability.side_effect = check_ability
            task.step1()
            interaction.right_click.assert_called_once()
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_SUCCESS)

    def test_end_fails_when_neither_icon_present(self):
        task = self._make_task(water_walk.WaterWalkEndTask)
        with (patch.object(water_walk, "ability_manager") as manager,
              patch.object(water_walk, "itt") as interaction):
            manager.check_current_ability.return_value = False
            task.step1()
            interaction.right_click.assert_not_called()
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)

    def test_route_actions_for_sylvan_glow_and_water_walk(self):
        task = object.__new__(route.AutoPathTask)
        task.session_id = "test"
        task.path_points = [
            SimpleNamespace(id=0, action=route.ACTION_SYLVAN_GLOW, position=[10, 20], move_mode=route.MOVE_MODE_WALK, point_type=route.POINT_TYPE_TARGET),
            SimpleNamespace(id=1, action=route.ACTION_WATER_WALK_START, position=[10, 20], move_mode=route.MOVE_MODE_WALK, point_type=route.POINT_TYPE_TARGET),
            SimpleNamespace(id=2, action=route.ACTION_WATER_WALK_END, position=[10, 20], move_mode=route.MOVE_MODE_WALK, point_type=route.POINT_TYPE_TARGET),
        ]
        task.curr_target_point_id = 0
        task.curr_position = None
        task.path_info = SimpleNamespace(test_mode=False)
        task.offset = 2
        task.move_controller = None
        task.check_stuck = Mock(return_value=False)
        task._handle_loop_segment_end = Mock(return_value=False)
        task.stop_move = task.change_to_walk = task.clear_stuck = task.log_to_gui = Mock()

        self.assertEqual(
            set(task.get_need_ability_list()),
            {ABILITY_NAME_SYLVAN_GLOW, ABILITY_NAME_WATER_WALK},
        )

        with (patch.object(route.nikki_map, "get_position", return_value=[10, 20]),
              patch.object(route.time, "sleep"),
              patch.object(sylvan_glow, "SylvanGlowTask") as sg_cls,
              patch.object(water_walk, "WaterWalkStartTask") as ww_start_cls,
              patch.object(water_walk, "WaterWalkEndTask") as ww_end_cls):
            sg_cls.return_value.task_run.return_value = TaskResult()
            ww_start_cls.return_value.task_run.return_value = TaskResult()
            ww_end_cls.return_value.task_run.return_value = TaskResult()

            self.assertFalse(task.inner_step_update_target())
            sg_cls.assert_called_once_with(session_id="test")
            sg_cls.return_value.task_run.assert_called_once()

            self.assertFalse(task.inner_step_update_target())
            ww_start_cls.assert_called_once_with(session_id="test")
            ww_start_cls.return_value.task_run.assert_called_once()

            self.assertTrue(task.inner_step_update_target())
            ww_end_cls.assert_called_once_with(session_id="test")
            ww_end_cls.return_value.task_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
