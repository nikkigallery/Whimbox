import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from whimbox.common.cvars import current_stop_flag
from whimbox.interaction.interaction_core import InteractionBGD, itt
from whimbox.common.scripts_manager import MacroStep
from whimbox.task.macro_task.run_macro_task import RunMacroTask
from whimbox.task.navigation_task.auto_path_task import AutoPathTask
from whimbox.task.task_template import TaskTemplate
from whimbox.task_manager import TaskManager


class StopReleasesHeldKeysTests(unittest.TestCase):
    def _make_fake_itt(self):
        fake = object.__new__(InteractionBGD)
        fake.hwnd_handler = MagicMock()
        fake.hwnd_handler.is_foreground.return_value = True
        fake.operation_lock = threading.Lock()
        fake._held_input_lock = threading.Lock()
        fake._held_keys = set()
        fake._held_mouse_buttons = set()
        fake.itt_exec = MagicMock()
        return fake

    def test_macro_handle_finally_releases_keys_even_after_stop_flag_set(self):
        fake_itt = self._make_fake_itt()
        stop_event = threading.Event()
        token = current_stop_flag.set(stop_event)
        try:
            # Press keyboard key and mouse button while running
            fake_itt.key_down("w")
            fake_itt.key_down("mouse_left")
            self.assertEqual(fake_itt._held_keys, {"w"})
            self.assertEqual(fake_itt._held_mouse_buttons, {"left"})

            # Simulate manual stop: stop_flag is now set
            stop_event.set()
            # Calling normal itt.key_up() would be skipped by @before_operation()
            fake_itt.key_up("w")
            fake_itt.itt_exec.key_up.assert_not_called()

            # RunMacroTask.handle_finally() must bypass @before_operation() via release_held_inputs()
            task = object.__new__(RunMacroTask)
            task.pressing_keys = {"w", "mouse_left"}
            with patch("whimbox.task.macro_task.run_macro_task.itt", fake_itt):
                task.handle_finally()

            fake_itt.itt_exec.key_up.assert_called_once_with("w")
            fake_itt.itt_exec.left_up.assert_called_once_with()
            self.assertEqual(fake_itt._held_keys, set())
            self.assertEqual(fake_itt._held_mouse_buttons, set())
            self.assertEqual(task.pressing_keys, set())
        finally:
            current_stop_flag.reset(token)

    def test_macro_long_gap_exits_promptly_on_stop(self):
        stop_event = threading.Event()
        token = current_stop_flag.set(stop_event)
        try:
            task = object.__new__(RunMacroTask)
            task.stop_flag = stop_event
            task.check_stop_func = None
            task.task_result = MagicMock(status="success")

            threading.Timer(0.08, stop_event.set).start()
            started = time.monotonic()
            task._execute_step(MacroStep(type="gap", duration=3.0))
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 0.8)
        finally:
            current_stop_flag.reset(token)

    def test_auto_path_clear_all_joins_controllers_before_releasing_keys(self):
        events: list[str] = []
        task = object.__new__(AutoPathTask)
        task.last_teleport_point_id = 0
        task.stop_flag = threading.Event()
        task.stop_flag.set()
        task.click_skip_monitor = None
        task.stop_move = MagicMock(side_effect=lambda: events.append("stop_move"))
        task.jump_controller = MagicMock()
        task.jump_controller.stop_threading.side_effect = lambda: events.append("jump_stop")
        task.jump_controller.join.side_effect = lambda: events.append("jump_join")
        task.move_controller = MagicMock()
        task.move_controller.stop_threading.side_effect = lambda: events.append("move_stop")
        task.move_controller.join.side_effect = lambda: events.append("move_join")

        with patch("whimbox.task.navigation_task.auto_path_task.itt") as mock_itt:
            mock_itt.release_held_inputs.side_effect = lambda: events.append("release")
            task.clear_all()

        self.assertLess(events.index("jump_join"), events.index("release"))
        self.assertLess(events.index("move_join"), events.index("release"))

    def test_auto_path_handle_finally_runs_clear_all_before_super(self):
        events: list[str] = []
        task = object.__new__(AutoPathTask)
        task.clear_all = MagicMock(side_effect=lambda: events.append("clear_all"))
        with patch.object(
            TaskTemplate,
            "handle_finally",
            side_effect=lambda self=None: events.append("super_finally"),
        ):
            task.handle_finally()
        self.assertEqual(events, ["clear_all", "super_finally"])

    def test_task_manager_stop_and_stop_all_release_held_inputs(self):
        mgr = TaskManager()
        rec = mgr.create(session_id="s1", tool_id="nikki.run_macro")
        mgr.set_state(rec.task_id, "RUNNING")

        with patch.object(itt, "release_held_inputs") as release:
            self.assertTrue(mgr.stop(rec.task_id))
            release.assert_called_once()

        rec2 = mgr.create(session_id="s1", tool_id="nikki.load_path")
        mgr.set_state(rec2.task_id, "RUNNING")
        with patch.object(itt, "release_held_inputs") as release:
            stopped = mgr.stop_all()
            self.assertEqual(len(stopped), 2)
            release.assert_called_once()

    def test_release_held_inputs_continues_when_one_key_fails(self):
        fake_itt = self._make_fake_itt()
        fake_itt._held_keys = {"a", "b"}
        fake_itt._held_mouse_buttons = {"left"}
        fake_itt.itt_exec.key_up.side_effect = [RuntimeError("boom"), None]

        fake_itt.release_held_inputs()

        self.assertEqual(fake_itt.itt_exec.key_up.call_count, 2)
        fake_itt.itt_exec.left_up.assert_called_once_with()
        self.assertEqual(fake_itt._held_keys, set())
        self.assertEqual(fake_itt._held_mouse_buttons, set())


if __name__ == "__main__":
    unittest.main()
