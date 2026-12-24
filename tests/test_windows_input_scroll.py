import unittest
from unittest.mock import patch

from whimbox.platform.windows.input import WindowsInputManager, win32con


class WindowsInputScrollTests(unittest.TestCase):
    def setUp(self):
        self.manager = WindowsInputManager()

    def test_mouse_scroll_normalizes_by_system_wheel_lines(self):
        cases = [
            (3, -15, -1800),
            (6, -15, -900),
            (10, -15, -540),
            (1, -15, -5400),
            (WindowsInputManager.WHEEL_PAGESCROLL, -15, -120),
            (WindowsInputManager.WHEEL_PAGESCROLL, 50, 120),
            (10, -1, -120),
        ]
        for scroll_lines, distance, expected_delta in cases:
            with self.subTest(scroll_lines=scroll_lines, distance=distance):
                with (
                    patch.object(self.manager, "_get_wheel_scroll_lines", return_value=scroll_lines),
                    patch("whimbox.platform.windows.input.win32api.mouse_event") as mouse_event,
                ):
                    self.manager.mouse_scroll(distance)
                mouse_event.assert_called_once_with(
                    win32con.MOUSEEVENTF_WHEEL, 0, 0, expected_delta, 0
                )

    def test_mouse_scroll_zero_distance_does_not_emit_event(self):
        with patch("whimbox.platform.windows.input.win32api.mouse_event") as mouse_event:
            self.manager.mouse_scroll(0)
        mouse_event.assert_not_called()

    def test_get_wheel_scroll_lines_falls_back_to_default_on_zero_or_failure(self):
        with patch("whimbox.platform.windows.input.ctypes.windll.user32.SystemParametersInfoW", return_value=0):
            self.assertEqual(self.manager._get_wheel_scroll_lines(), 3)

        def _write_zero(_action, _ui_param, pv_param, _win_ini):
            return 1

        with patch(
            "whimbox.platform.windows.input.ctypes.windll.user32.SystemParametersInfoW",
            side_effect=_write_zero,
        ):
            self.assertEqual(self.manager._get_wheel_scroll_lines(), 3)

        with patch(
            "whimbox.platform.windows.input.ctypes.windll.user32.SystemParametersInfoW",
            side_effect=OSError("boom"),
        ):
            self.assertEqual(self.manager._get_wheel_scroll_lines(), 3)


if __name__ == "__main__":
    unittest.main()
