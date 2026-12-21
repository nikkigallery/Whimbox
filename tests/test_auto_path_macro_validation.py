import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from whimbox.common.scripts_manager import PathInfo, PathPoint, PathRecord
from whimbox.task.navigation_task.auto_path_task import AutoPathTask
from whimbox.task.task_template import (
    STATE_TYPE_FAILED,
    STEP_NAME_FINISH,
    TaskResult,
)
from whimbox.view_and_move.cvars import ACTION_MACRO, MOVE_MODE_WALK, POINT_TYPE_TARGET


def _build_macro_path(*, macro_names: list[str], test_mode: bool = False) -> PathRecord:
    points = [
        PathPoint(
            id=idx,
            move_mode=MOVE_MODE_WALK,
            point_type=POINT_TYPE_TARGET,
            action=ACTION_MACRO,
            action_params=name,
            position=[0.0, 0.0],
        )
        for idx, name in enumerate(macro_names)
    ]
    return PathRecord(
        info=PathInfo(
            name="测试宏路线",
            map="miraland",
            version="2.2",
            test_mode=test_mode,
        ),
        points=points,
    )


class AutoPathMacroValidationTests(unittest.TestCase):
    def test_missing_macro_raises_before_route_starts(self) -> None:
        record = _build_macro_path(macro_names=["缺失宏A", "缺失宏A", "缺失宏B"])
        with (
            patch(
                "whimbox.task.navigation_task.auto_path_task.convert_GameLoc_to_PngMapPx",
                return_value=(100.0, 100.0),
            ),
            patch(
                "whimbox.task.navigation_task.auto_path_task.scripts_manager.query_macro",
                return_value=None,
            ),
        ):
            with self.assertRaises(ValueError) as ctx:
                AutoPathTask(session_id="test", path_record=record)

        msg = str(ctx.exception)
        self.assertIn("测试宏路线", msg)
        self.assertIn("缺失宏A, 缺失宏B", msg)

    def test_test_mode_skips_missing_macro_validation(self) -> None:
        record = _build_macro_path(macro_names=["缺失宏A"], test_mode=True)
        with (
            patch(
                "whimbox.task.navigation_task.auto_path_task.convert_GameLoc_to_PngMapPx",
                return_value=(100.0, 100.0),
            ),
            patch(
                "whimbox.task.navigation_task.auto_path_task.scripts_manager.query_macro",
                return_value=None,
            ) as query_mock,
        ):
            task = AutoPathTask(session_id="test", path_record=record)
            self.assertEqual(task.path_info.name, "测试宏路线")
            query_mock.assert_not_called()

    def test_runtime_macro_failure_stops_route_and_preserves_failed_result(self) -> None:
        record = _build_macro_path(macro_names=["存在的宏"])
        with (
            patch(
                "whimbox.task.navigation_task.auto_path_task.convert_GameLoc_to_PngMapPx",
                return_value=(100.0, 100.0),
            ),
            patch(
                "whimbox.task.navigation_task.auto_path_task.scripts_manager.query_macro",
                return_value=SimpleNamespace(info=SimpleNamespace(name="存在的宏")),
            ),
        ):
            task = AutoPathTask(session_id="test", path_record=record)

        task.curr_target_point_id = 0
        task.curr_position = [100.0, 100.0]
        task.check_stuck = Mock(return_value=False)
        task.stop_move = Mock()
        task.change_to_walk = Mock()
        task.clear_stuck = Mock()
        task.need_stop = Mock(return_value=False)
        task.check_interruption = Mock()
        task.inner_step_change_view = Mock()
        task.inner_step_control_move = Mock()

        failed_macro_res = TaskResult(
            status=STATE_TYPE_FAILED,
            message='宏"存在的宏"只支持16:9分辨率，请修改游戏设置',
        )
        with (
            patch("whimbox.task.navigation_task.auto_path_task.itt.key_press"),
            patch(
                "whimbox.task.navigation_task.auto_path_task.nikki_map.get_position",
                return_value=[100.0, 100.0],
            ),
            patch(
                "whimbox.task.macro_task.run_macro_task.RunMacroTask",
                return_value=Mock(task_run=Mock(return_value=failed_macro_res)),
            ),
        ):
            next_step = task.step1()

        self.assertEqual(next_step, STEP_NAME_FINISH)
        self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)
        self.assertIn("只支持16:9分辨率", task.task_result.message)


class DashboardPathRunTests(unittest.TestCase):
    def test_record_path_run_and_overview(self) -> None:
        import tempfile
        from whimbox import dashboard

        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch("whimbox.common.path_lib.CONFIG_PATH", tmp_dir):
                dashboard.record_path_run("测试采集路线", "success", "路线「测试采集路线」跑图完成")
                dashboard.record_path_run("测试宏路线", "failed", "缺少所需的宏")
                summary = dashboard.overview()

        runs = summary.get("path_runs") or []
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["path_name"], "测试宏路线")
        self.assertEqual(runs[0]["status"], "failed")
        self.assertEqual(runs[1]["path_name"], "测试采集路线")
        self.assertEqual(runs[1]["status"], "success")
        self.assertTrue(runs[0]["finished_at"])


if __name__ == "__main__":
    unittest.main()
