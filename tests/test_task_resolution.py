import sys
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

if sys.platform == "win32":
    from whimbox.platform.windows import task_resolution as res
    from whimbox.common import task_resolution as scopes


@unittest.skipUnless(sys.platform == "win32", "Windows window geometry")
class TaskResolutionTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.gui = stack.enter_context(patch.object(res, "gui"))
        api = stack.enter_context(patch.object(res, "win32api"))
        self.pid = stack.enter_context(patch.object(res.win32process, "GetWindowThreadProcessId"))
        self.pid.return_value = (2, 1)
        stack.enter_context(patch.object(res.time, "sleep"))
        self.gui.GetClassName.return_value = "UnrealWindow"
        self.gui.GetWindowLong.return_value = res._FRAME
        self.gui.GetWindowPlacement.return_value = (0, 3, (0, 0), (0, 0), (-2200, 40, -100, 1320))
        self.gui.GetClientRect.return_value = (0, 0, 2560, 1440)
        self.monitor = {"Monitor": (-2560, 0, 0, 1440), "Work": (-2560, 0, 0, 1400)}
        api.GetMonitorInfo.return_value = self.monitor

    def test_maximized_secondary_monitor_restored(self):
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 2
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPos.assert_called_once_with(5, 0, -2240, 160, 1920, 1080, res._FLAGS)
        restore()
        self.gui.SetWindowPlacement.assert_called_once_with(5, self.gui.GetWindowPlacement.return_value)

    def test_unchanged_and_small_monitor_do_not_mutate_window(self):
        self.gui.GetClientRect.return_value = (0, 0, 1920, 1080)
        self.assertIsNone(res.resize_game_window(5, 1, scopes.DEFAULT_TARGET))
        self.monitor.update(Monitor=(0, 0, 1366, 768), Work=(0, 0, 1366, 720))
        self.gui.GetClientRect.return_value = (0, 0, 1280, 720)
        self.assertIsNone(res.resize_game_window(5, 1, scopes.DEFAULT_TARGET))
        self.gui.SetWindowPos.assert_not_called()
        self.gui.SetWindowLong.assert_not_called()

    def test_legacy_macro_uses_1200_pixels(self):
        self.gui.GetClientRect.side_effect = [(0, 0, 1920, 1080)] + [(0, 0, 1920, 1200)] * 2
        restore = res.resize_game_window(5, 1, (1920, 1200))
        self.gui.SetWindowPos.assert_called_once_with(5, 0, -2240, 100, 1920, 1200, res._FLAGS)
        restore()
        self.gui.SetWindowPlacement.assert_called_once()

    def test_macro_override_restores_parent_on_stop(self):
        handler = Mock(pid=1)
        handler.get_handle.return_value = 5
        handler.is_minimized.return_value = False
        restored = []
        def resize(hwnd, pid, target):
            return lambda: restored.append(target)
        with patch.dict(sys.modules, {"whimbox.common.handle_lib": Mock(HANDLE_OBJ=handler)}), \
                patch.object(res, "resize_game_window", side_effect=resize) as change:
            with scopes.resolution_session():
                scopes.prepare_game_resolution(entered_game=True)
                with self.assertRaises(InterruptedError), scopes.macro_resolution_session("16:10"):
                    scopes.prepare_game_resolution(entered_game=True)
                    with scopes.macro_resolution_session("16:10"):
                        scopes.prepare_game_resolution(entered_game=True)
                        raise InterruptedError
                self.assertEqual(restored, [(1920, 1200)])
                scopes.prepare_game_resolution(entered_game=True)
            self.assertEqual(change.call_count, 2)
            self.assertEqual(restored, [(1920, 1200), (1920, 1080)])

    def test_game_rejects_resize_rolls_back(self):
        with self.assertRaises(RuntimeError):
            res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPlacement.assert_called_once()

    def test_destroyed_or_replaced_target_is_not_restored(self):
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 2
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.pid.return_value = (2, 999)
        restore()
        self.gui.SetWindowPlacement.assert_not_called()

    def test_cold_start_nested_scope_and_stop(self):
        handler = Mock(pid=1)
        handler.get_handle.side_effect = [None, 5, 5, 5]
        handler.is_minimized.return_value = False
        restore = Mock()
        with patch.dict(sys.modules, {
            "whimbox.common.handle_lib": Mock(HANDLE_OBJ=handler),
            "whimbox.ui.ui": Mock(ui_control=Mock(is_valid_page=Mock(return_value=False))),
        }), patch.object(res, "resize_game_window", return_value=restore) as resize:
            with self.assertRaises(InterruptedError), scopes.resolution_session():
                scopes.prepare_game_resolution()
                scopes.prepare_game_resolution()  # 有窗口，但还在登录或加载
                resize.assert_not_called()
                with scopes.resolution_session():
                    scopes.prepare_game_resolution(entered_game=True)
                scopes.prepare_game_resolution()
                restore.assert_not_called()
                raise InterruptedError
            resize.assert_called_once_with(5, 1, scopes.DEFAULT_TARGET)
            restore.assert_called_once_with()

