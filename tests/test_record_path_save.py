import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from unittest.mock import Mock, patch

from whimbox.common.cvars import current_stop_flag
from whimbox.task.navigation_task import record_path_task
from whimbox.task.navigation_task.record_path_task import RecordPathTask
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_STOP, TaskResult, TaskStep
from whimbox.common.scripts_manager import PathPoint


class RecordPathSaveTests(unittest.TestCase):
    def make_task(self):
        task = object.__new__(RecordPathTask)
        task._lock = Lock()
        task._recording_active = False
        task.stop_flag = Event()
        task.step_sleep = 0
        task.is_top_level_task = True
        task.task_result = TaskResult()
        task.log_to_gui = Mock()
        task.path_point_list = [
            PathPoint(id=0, move_mode=record_path_task.MOVE_MODE_WALK,
                      point_type=record_path_task.POINT_TYPE_TARGET,
                      action=record_path_task.ACTION_TELEPORT, position=[10, 20]),
            PathPoint(id=1, move_mode=record_path_task.MOVE_MODE_WALK,
                      point_type=record_path_task.POINT_TYPE_PASS, position=[12, 20]),
        ]
        task.step_order = ["step2"]
        task.steps_dict = {"step2": TaskStep(task.step2)}
        return task

    def test_stop_during_capture_saves_without_special_points(self):
        task = self.make_task()
        capture = record_path_task.itt.capture

        def stop_then_capture(*args, **kwargs):
            task.stop_flag.set()
            return capture(*args, **kwargs)

        token = current_stop_flag.set(task.stop_flag)
        self.addCleanup(current_stop_flag.reset, token)
        with (
            TemporaryDirectory() as directory,
            patch.object(record_path_task.itt, "capture", side_effect=stop_then_capture) as screenshot,
            patch.object(record_path_task.nikki_map, "get_position", return_value=[13, 20]) as get_position,
            patch.object(record_path_task.nikki_map, "update_region_and_map_name", return_value=("test", "miraland")),
            patch.object(record_path_task, "convert_PngMapPx_to_GameLoc", side_effect=lambda pos, *_args, **_kwargs: pos),
            patch.object(record_path_task, "SCRIPT_PATH", directory),
            patch("whimbox.task.task_template.back_to_page_main"),
        ):
            result = task._task_run()
            task.handle_finally()  # 重复收尾不能再写入文件。
            paths = list(Path(directory).glob("*.json"))
            self.assertEqual(len(paths), 1)
            points = json.loads(paths[0].read_text(encoding="utf-8"))["points"]

        self.assertEqual(result.status, "success")
        self.assertEqual(points[-1]["position"], [13, 20])
        self.assertEqual(points[-1]["point_type"], record_path_task.POINT_TYPE_TARGET)
        self.assertFalse(any(point.get("action") == record_path_task.ACTION_PICK_UP for point in points))
        screenshot.assert_called_once()
        get_position.assert_called_once_with(use_cache=True)

    def test_stop_before_recording_does_not_save(self):
        task = self.make_task()
        task.stop_flag.set()
        with patch.object(task, "save_path") as save, patch("whimbox.task.task_template.back_to_page_main"):
            result = task._task_run()
        self.assertEqual(result.status, STATE_TYPE_STOP)
        save.assert_not_called()

    def test_save_failure_is_reported_instead_of_generic_stop(self):
        task = self.make_task()
        task._recording_active = True
        task.stop_flag.set()
        with (patch.object(task, "save_path", side_effect=OSError("cannot write")),
              patch("whimbox.task.task_template.back_to_page_main"),
              patch.object(record_path_task.logger, "exception") as log_error):
            task.handle_finally()
        self.assertEqual(task.task_result.status, STATE_TYPE_FAILED)
        self.assertIn("cannot write", task.task_result.message)
        log_error.assert_called_once()

    def test_save_after_stop_uses_cached_position_and_move_mode(self):
        task = object.__new__(RecordPathTask)
        task._lock = Lock()
        task.path_point_list = [
            PathPoint(
                id=0,
                move_mode=record_path_task.MOVE_MODE_JUMP,
                point_type=record_path_task.POINT_TYPE_TARGET,
                position=[10, 20],
            )
        ]
        task.log_to_gui = Mock()
        task.update_task_result = Mock()

        with (
            patch.object(record_path_task.nikki_map, "get_position", return_value=[12, 34]) as get_position,
            patch.object(record_path_task.nikki_map, "update_region_and_map_name", return_value=("test", "miraland")),
            patch.object(record_path_task, "get_move_mode_in_game", side_effect=AssertionError("must not capture after stop")),
            patch.object(record_path_task, "convert_PngMapPx_to_GameLoc", side_effect=lambda pos, *_args, **_kwargs: pos),
            patch.object(record_path_task, "optimize_path"),
            patch.object(record_path_task, "save_json") as save_json,
            patch.object(record_path_task.os.path, "exists", return_value=True),
        ):
            task.save_path()

        get_position.assert_called_once_with(use_cache=True)
        saved_points = save_json.call_args.args[0]["points"]
        self.assertEqual(saved_points[-1]["position"], [12.0, 34.0])
        self.assertEqual(saved_points[-1]["move_mode"], record_path_task.MOVE_MODE_JUMP)
        self.assertEqual(saved_points[-1]["point_type"], record_path_task.POINT_TYPE_TARGET)
        task.update_task_result.assert_called_once()


if __name__ == "__main__":
    unittest.main()
