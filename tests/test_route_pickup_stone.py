import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from whimbox.ability.cvar import ABILITY_NAME_STONE
from whimbox.action import pickup_stone
from whimbox.common.scripts_manager import PathRecord
from whimbox.task.navigation_task import auto_path_task as route
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH, TaskResult


class RoutePickupStoneTests(unittest.TestCase):
    def make_task(self, *, test_mode=False):
        record = PathRecord.model_validate({
            "info": {"name": "鉴石路线", "version": "2.2", "test_mode": test_mode},
            "points": [{
                "id": 1, "move_mode": "WALK", "point_type": "TARGET",
                "action": "PICKUP_STONE", "position": [10, 20],
            }],
        })
        task = object.__new__(route.AutoPathTask)
        task.session_id = "test"
        task.path_points = record.points
        task.path_info = record.info
        task.curr_target_point_id = 0
        task.curr_position = None
        task.offset = 2
        task.material_count_dict = {"测试石材": 2}
        task.check_stuck = Mock(return_value=False)
        task._handle_loop_segment_end = Mock(return_value=False)
        task.stop_move = task.change_to_walk = task.clear_stuck = task.log_to_gui = Mock()
        return task

    def test_stone_action_requires_ability_and_adds_collected_materials(self):
        task = self.make_task()
        self.assertEqual(task.get_need_ability_list(), [ABILITY_NAME_STONE])
        with (patch.object(route.nikki_map, "get_position", return_value=[10, 20]),
              patch.object(pickup_stone, "PickupStoneTask") as pickup):
            pickup.return_value.task_run.return_value = TaskResult(data={"测试石材": 3})
            self.assertTrue(task.inner_step_update_target())

        pickup.assert_called_once_with(session_id="test")
        pickup.return_value.task_run.assert_called_once_with()
        self.assertEqual(task.material_count_dict, {"测试石材": 5})

    def test_stone_action_does_not_collect_in_route_test_mode(self):
        task = self.make_task(test_mode=True)
        with (patch.object(route.nikki_map, "get_position", return_value=[10, 20]),
              patch.object(route.time, "sleep"),
              patch.object(pickup_stone, "PickupStoneTask") as pickup):
            self.assertTrue(task.inner_step_update_target())

        pickup.assert_not_called()
        self.assertEqual(task.material_count_dict, {"测试石材": 2})

    def test_stone_task_reports_an_ability_switch_failure(self):
        task = SimpleNamespace(update_task_result=Mock())
        with patch.object(pickup_stone.ability_manager, "change_ability", return_value=False):
            self.assertEqual(pickup_stone.PickupStoneTask.step1(task), STEP_NAME_FINISH)
        task.update_task_result.assert_called_once_with(status=STATE_TYPE_FAILED, message="切换鉴石能力失败")
