import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
from whimbox.map.detection.map_assets import StarSeaMap
from whimbox.task.daily_task.starsea_task import meteor_task as meteor


class MeteorTests(unittest.TestCase):
    def test_match_rendered_starsea_map_at_all_four_targets(self):
        # Construct 1080p map views from the bundled map (no game or user scripts).
        for i, (cx, cy) in enumerate(((1366, 954), (1516, 1014), (1259, 785), (892, 902)), 1):
            with self.subTest(i=i):
                view = StarSeaMap.img[cy-167:cy+168, cx-297:cx+298]
                image = cv2.cvtColor(cv2.resize(view, (1920, 1080)), cv2.COLOR_GRAY2BGR)
                prediction = meteor.predict_bigmap(image, meteor.MAP_NAME_STARSEA)
                self.assertEqual(meteor.select_meteor_route(prediction.position), f"星海拾光_召唤流星{i}")

    def test_unknown_and_between_targets(self):
        for pos in [(1669, 2038), (2882, 1968), (0, 0), (float("nan"), 0)]:
            self.assertIsNone(meteor.select_meteor_route(pos))

    def task_at(self, index):
        task = object.__new__(meteor.MeteorTask)
        task.session_id = "test"
        task.need_stop = Mock(return_value=False)
        task._open_target = Mock(return_value=True)
        task._locate = Mock(return_value=meteor.METEOR_TARGETS[index])
        task.log_to_gui = Mock()
        task.update_task_result = Mock()
        return task

    def test_missing_route_is_reported_without_credit(self):
        task = self.task_at(1)
        with patch.object(meteor.scripts_manager, "query_path", return_value=None) as lookup, patch.object(meteor, "AutoPathTask") as run:
            task.step1()
        lookup.assert_called_once_with(path_name="星海拾光_召唤流星2", return_one=True)
        run.assert_not_called()
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], meteor.STATE_TYPE_FAILED)
        self.assertIn("星海拾光_召唤流星2", task.update_task_result.call_args.kwargs["message"])

    def test_dispatches_only_selected_route(self):
        task = self.task_at(3)
        record = SimpleNamespace(info=SimpleNamespace(map="starsea"))
        with (patch.object(meteor.scripts_manager, "query_path", return_value=record) as lookup,
              patch.object(meteor, "back_to_page_main", return_value=True),
              patch.object(meteor, "AutoPathTask") as run):
            run.return_value.task_run.return_value = SimpleNamespace(status="success", message="done")
            task.step1()
        lookup.assert_called_once_with(path_name="星海拾光_召唤流星4", return_one=True)
        run.assert_called_once_with(session_id="test", path_record=record)
        task.update_task_result.assert_called_once_with(status="success", message="done")

    def test_no_target_map_does_not_start_route(self):
        task = self.task_at(0)
        task._open_target.return_value = False
        with patch.object(meteor, "AutoPathTask") as run:
            task.step1()
        task._locate.assert_not_called()
        run.assert_not_called()
        self.assertEqual(task.update_task_result.call_args.kwargs["status"], meteor.STATE_TYPE_FAILED)
