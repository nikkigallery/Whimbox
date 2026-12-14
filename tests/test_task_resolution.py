import sys
import unittest
from contextlib import ExitStack, nullcontext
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
        clock = stack.enter_context(patch.object(res, "time"))
        now = [0.0]
        clock.sleep.side_effect = lambda seconds: now.__setitem__(0, now[0] + seconds)
        clock.monotonic.side_effect = lambda: now[0]
        self.gui.GetForegroundWindow.return_value = 5
        self.capture = Mock(return_value=Mock(shape=(1080, 1920, 4)))
        self.manager = stack.enter_context(patch.object(res, "get_capture_manager")).return_value
        self.manager.resize_probe.side_effect = lambda *args: nullcontext(self.capture)
        self.gui.GetClassName.return_value = "UnrealWindow"
        self.gui.GetWindowLong.return_value = res._FRAME
        self.gui.GetWindowPlacement.return_value = (0, 3, (0, 0), (0, 0), (-2200, 40, -100, 1320))
        self.gui.GetWindowRect.return_value = (-2560, 0, 0, 1440)
        self.gui.GetClientRect.return_value = (0, 0, 2560, 1440)
        self.gui.IsWindowVisible.return_value = True
        self.gui.IsIconic.return_value = False
        self.gui.IsZoomed.return_value = True
        self.monitor = {"Monitor": (-2560, 0, 0, 1440), "Work": (-2560, 0, 0, 1400)}
        api.GetMonitorInfo.return_value = self.monitor

    def test_maximized_secondary_monitor_restored(self):
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 4 + [(0, 0, 2560, 1440)]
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
        self.gui.GetClientRect.side_effect = [(0, 0, 1920, 1080)] + [(0, 0, 1920, 1200)] * 4 + [(0, 0, 1920, 1080)]
        self.capture.return_value.shape = (1200, 1920, 4)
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

    def test_relogin_same_window_rechecks_but_restores_only_original_placement(self):
        handler = Mock(pid=1)
        handler.get_handle.return_value = 5
        handler.is_minimized.return_value = False
        original, second = Mock(), Mock()
        with patch.dict(sys.modules, {"whimbox.common.handle_lib": Mock(HANDLE_OBJ=handler)}), \
                patch.object(res, "resize_game_window", side_effect=[None, original, second]) as resize:
            with scopes.resolution_session():
                for _ in range(3):
                    scopes.prepare_game_resolution(entered_game=True, recheck=True)
                    scopes.prepare_game_resolution()  # nested tasks still skip repeated preparation
                original.assert_not_called()
            self.assertEqual(resize.call_count, 3)
            original.assert_called_once_with()
            second.assert_not_called()

    def test_destroyed_or_replaced_target_is_not_restored(self):
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 4
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.pid.return_value = (2, 999)
        restore()
        self.gui.SetWindowPlacement.assert_not_called()

    def test_foreground_exclusive_signature_rejected_without_mutation(self):
        self.gui.GetWindowLong.side_effect = lambda h, index: 0x14000000 if index == res.c.GWL_STYLE else 0x40008
        self.gui.ClientToScreen.side_effect = lambda h, xy: (xy[0] - 2560, xy[1])
        with self.assertRaisesRegex(scopes.ResolutionSafetyError, "^游戏处于「全屏模式」，请先将游戏改为「全屏窗口模式」或「窗口模式」后，再运行奇想盒$"):
            res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPos.assert_not_called()
        self.gui.SetWindowPlacement.assert_not_called()
        self.manager.resize_probe.assert_not_called()

    def test_unfocused_window_is_not_classified_or_modified(self):
        self.gui.GetForegroundWindow.return_value = 99
        with self.assertRaisesRegex(scopes.ResolutionSafetyError, "前台"):
            res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPos.assert_not_called()

    def test_borderless_transition_waits_for_two_consecutive_target_frames(self):
        self.gui.GetWindowLong.side_effect = lambda h, index: 0x94000000 if index == res.c.GWL_STYLE else 0x40000
        self.gui.SetWindowPos.side_effect = lambda *args: setattr(self.gui.GetClientRect, "return_value", (0,0,1920,1080))
        good = self.capture.return_value
        self.capture.side_effect = [ValueError("old WGC frame"), good, Mock(shape=(1600,2560,4)), good, good]
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.assertEqual(self.capture.call_count, 5)
        restore()

    def test_stale_frames_roll_back_and_fail_without_retry(self):
        self.gui.SetWindowPos.side_effect = lambda *args: setattr(self.gui.GetClientRect, "return_value", (0,0,1920,1080))
        self.capture.side_effect = ValueError("old WGC frame")
        with self.assertRaisesRegex(scopes.ResolutionSafetyError, "画面与窗口"):
            res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPlacement.assert_called_once()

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

    def test_borderless_normal_restores_via_saved_rect_ignoring_stale_placement(self):
        self.gui.GetWindowLong.side_effect = lambda h, index: 0x94000000 if index == res.c.GWL_STYLE else 0x40000
        self.gui.GetWindowPlacement.return_value = (0, res.c.SW_SHOWNORMAL, (-1, -1), (-1, -1), (-32000, -32000, -31000, -31000))
        self.gui.GetWindowRect.return_value = (-2560, 0, 0, 1440)
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 4 + [(0, 0, 2560, 1440)] * 2
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.SetWindowPos.reset_mock()
        restore()
        self.gui.SetWindowPlacement.assert_not_called()
        self.gui.SetWindowPos.assert_called_once_with(5, 0, -2560, 0, 2560, 1440, res._FLAGS)

    def test_offscreen_saved_rect_is_pulled_onto_online_monitor(self):
        self.gui.GetWindowLong.side_effect = lambda h, index: 0x94000000 if index == res.c.GWL_STYLE else 0x40000
        self.gui.GetWindowPlacement.return_value = (0, res.c.SW_SHOWNORMAL, (-1, -1), (-1, -1), (-2560, 0, 0, 1440))
        self.gui.GetWindowRect.return_value = (-2560, 0, 0, 1440)
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 4 + [(0, 0, 1920, 1080)] * 2
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        # Simulate secondary monitor disconnected before restore; only 1920x1080 primary remains.
        self.monitor.update(Monitor=(0, 0, 1920, 1080), Work=(0, 0, 1920, 1040))
        self.gui.GetWindowRect.return_value = (0, 0, 1920, 1080)
        self.gui.SetWindowPos.reset_mock()
        restore()
        self.gui.SetWindowPlacement.assert_not_called()
        self.gui.SetWindowPos.assert_called_once_with(5, 0, 0, 0, 1920, 1080, res._FLAGS)

    def test_hidden_or_minimized_after_restore_is_made_visible(self):
        self.gui.GetWindowLong.side_effect = lambda h, index: 0x94000000 if index == res.c.GWL_STYLE else 0x40000
        self.gui.GetWindowPlacement.return_value = (0, res.c.SW_SHOWNORMAL, (-1, -1), (-1, -1), (-2560, 0, 0, 1440))
        self.gui.GetWindowRect.return_value = (-2560, 0, 0, 1440)
        self.gui.GetClientRect.side_effect = [(0, 0, 2560, 1440)] + [(0, 0, 1920, 1080)] * 4 + [(0, 0, 2560, 1440)] * 2
        restore = res.resize_game_window(5, 1, scopes.DEFAULT_TARGET)
        self.gui.IsWindowVisible.return_value = False
        self.gui.ShowWindow.reset_mock()
        restore()
        self.gui.ShowWindow.assert_called_once_with(5, res.c.SW_SHOWNOACTIVATE)

