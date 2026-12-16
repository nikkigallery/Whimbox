import unittest
from unittest.mock import Mock, patch

from whimbox.action import water_walk
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS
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


if __name__ == "__main__":
    unittest.main()
