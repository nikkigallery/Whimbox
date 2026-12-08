import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from whimbox.plugins.game_nikki import main as nikki


class ScriptGameStartTests(unittest.TestCase):
    def setUp(self):
        self.context = {"stop_event": Event(), "run_id": "script-run"}
        self.success = {"status": "success", "message": ""}
        self.path = object()
        self.macro = SimpleNamespace(info=SimpleNamespace(name="测试宏", aspect_ratio=None))

    def test_route_starts_game_and_enters_before_running(self):
        actions = Mock()
        actions.run.side_effect = [self.success, self.success, self.success]
        actions.check.return_value = {}
        with (patch.object(nikki, "_game_window_available", return_value=False),
              patch.object(nikki.scripts_manager, "query_path", return_value=self.path),
              patch.object(nikki.TaskAdapter, "run", actions.run),
              patch.object(nikki, "_check_game_ok", actions.check)):
            result = nikki.run_load_path("session", {"path_name": "测试路线"}, self.context)

        self.assertEqual(result, self.success)
        self.assertEqual(actions.mock_calls, [
            call.run(nikki.StartGameTask, "session", {}, self.context),
            call.run(nikki.EnterGameTask, "session", {}, self.context),
            call.check(session_id="session"),
            call.run(nikki.AutoPathTask, "session", {"path_record": self.path}, self.context),
        ])

    def test_macro_skips_login_if_startup_reports_already_in_game(self):
        with (patch.object(nikki, "_game_window_available", return_value=False),
              patch.object(nikki.scripts_manager, "query_macro", return_value=self.macro),
              patch.object(nikki, "_check_game_ok", return_value={}),
              patch.object(nikki.TaskAdapter, "run", side_effect=[
                  {"status": "success", "message": "已成功进入游戏"}, self.success,
              ]) as run):
            nikki.run_run_macro("session", {"macro_name": "测试宏"}, self.context)

        self.assertEqual(run.call_args_list, [
            call(nikki.StartGameTask, "session", {}, self.context),
            call(nikki.RunMacroTask, "session", {"macro_filename": "测试宏"}, self.context),
        ])

    def test_running_game_is_not_restarted_even_if_the_handle_was_stale(self):
        with (patch.object(nikki.HANDLE_OBJ, "is_alive", side_effect=[False, True, True]),
              patch.object(nikki.HANDLE_OBJ, "refresh_handle") as refresh,
              patch.object(nikki.HANDLE_OBJ, "check_shape", return_value=(True, 1920, 1080)),
              patch.object(nikki.HANDLE_OBJ, "set_foreground"),
              patch.object(nikki.time, "sleep"),
              patch.object(nikki.scripts_manager, "query_macro", return_value=self.macro),
              patch.object(nikki.TaskAdapter, "run", return_value=self.success) as run):
            nikki.run_run_macro("session", {"macro_name": "测试宏"}, self.context)

        refresh.assert_called_once_with()
        run.assert_called_once_with(nikki.RunMacroTask, "session", {"macro_filename": "测试宏"}, self.context)

    def test_startup_or_login_failure_stops_before_script(self):
        for results in ([{"status": "failed"}], [self.success, {"status": "stop"}]):
            with (self.subTest(results=results),
                  patch.object(nikki, "_game_window_available", return_value=False),
                  patch.object(nikki.scripts_manager, "query_path", return_value=self.path),
                  patch.object(nikki, "_check_game_ok") as check,
                  patch.object(nikki.TaskAdapter, "run", side_effect=results) as run):
                result = nikki.run_load_path("session", {"path_name": "测试路线"}, self.context)
            self.assertEqual(result, results[-1])
            self.assertEqual(run.call_count, len(results))
            check.assert_not_called()

    def test_cancellation_between_start_and_login(self):
        def cancel_after_start(*args):
            self.context["stop_event"].set()
            return self.success

        with (patch.object(nikki, "_game_window_available", return_value=False),
              patch.object(nikki.scripts_manager, "query_path", return_value=self.path),
              patch.object(nikki.TaskAdapter, "run", side_effect=cancel_after_start) as run):
            result = nikki.run_load_path("session", {"path_name": "测试路线"}, self.context)

        self.assertEqual(result["status"], "stop")
        run.assert_called_once_with(nikki.StartGameTask, "session", {}, self.context)

    def test_missing_script_does_not_start_game_and_music_still_requires_running_game(self):
        with (patch.object(nikki, "_game_window_available", return_value=False),
              patch.object(nikki.scripts_manager, "query_path", return_value=None),
              patch.object(nikki.TaskAdapter, "run") as run):
            route = nikki.run_load_path("session", {"path_name": "不存在的路线"}, self.context)
            music = nikki.run_play_music("session", {"music_name": "测试乐谱"}, self.context)

        self.assertIn("不存在", route["message"])
        self.assertIn("游戏未启动", music["message"])
        run.assert_not_called()

    def test_custom_flow_starts_game_once_before_running_selected_steps(self):
        items = [
            {"id": "1", "enabled": True, "type": "path", "script_name": "测试路线"},
            {"id": "2", "enabled": True, "type": "macro", "script_name": "测试宏"},
        ]
        actions = Mock()
        actions.run.side_effect = [self.success, self.success, self.success]
        actions.check.return_value = {}
        with (patch.object(nikki.CustomFlowTask, "load_items", return_value=items) as load,
              patch.object(nikki, "_game_window_available", return_value=False),
              patch.object(nikki, "_check_game_ok", actions.check),
              patch.object(nikki.TaskAdapter, "run", actions.run)):
            result = nikki.TOOL_FUNCS["nikki.custom_flow"]("session", {"flow_id": "test-flow"}, self.context)

        load.assert_called_once_with("test-flow")
        self.assertEqual(result, self.success)
        self.assertEqual(actions.mock_calls, [
            call.run(nikki.StartGameTask, "session", {}, self.context),
            call.run(nikki.EnterGameTask, "session", {}, self.context),
            call.check(session_id="session"),
            call.run(nikki.CustomFlowTask, "session", {"items": items}, self.context),
        ])

    def test_custom_flow_with_no_enabled_steps_does_not_start_game(self):
        with (patch.object(nikki.CustomFlowTask, "load_items", return_value=[{"enabled": False}]),
              patch.object(nikki, "_game_window_available") as check,
              patch.object(nikki.TaskAdapter, "run") as run):
            result = nikki.run_custom_flow("session", {}, self.context)

        self.assertEqual(result["status"], "failed")
        check.assert_not_called()
        run.assert_not_called()
