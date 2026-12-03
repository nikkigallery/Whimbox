"""Tests for the 挑战失败 detection / 退出 button template matching."""
from __future__ import annotations

import unittest

import cv2
import numpy as np

from whimbox.interaction.bg_failure_recovery import find_exit_button


class TestExitButtonMatching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Build a synthetic window frame: purple background + the real button
        # template pasted at a known location, so the test has no external
        # screenshot dependency.
        cls.tpl = cv2.imread(
            "I:/Projects/Whimbox/whimbox/assets/imgs/shuttle_exit_button.png",
            cv2.IMREAD_COLOR,
        )
        assert cls.tpl is not None, "template asset missing"

    def _make_frame(self, scale: float, px: int, py: int):
        frame = np.full((900, 1300, 3), (150, 50, 180), dtype=np.uint8)
        th, tw = int(self.tpl.shape[0] * scale), int(self.tpl.shape[1] * scale)
        tpl = cv2.resize(self.tpl, (tw, th), interpolation=cv2.INTER_AREA)
        frame[py : py + th, px : px + tw] = tpl
        return frame

    def test_match_at_native_scale(self):
        frame = self._make_frame(1.0, 400, 500)
        result = find_exit_button(frame, window_width=1300)
        self.assertIsNotNone(result)
        cx, cy, score, _ = result
        self.assertGreater(score, 0.9)
        self.assertAlmostEqual(cx, 400 + self.tpl.shape[1] // 2, delta=6)
        self.assertAlmostEqual(cy, 500 + self.tpl.shape[0] // 2, delta=6)

    def test_match_at_larger_window_scale(self):
        # User's window is wider than the template's base 1282px.
        frame = self._make_frame(1.15, 450, 550)
        result = find_exit_button(frame, window_width=1500)
        self.assertIsNotNone(result)
        cx, cy, score, _ = result
        self.assertGreater(score, 0.9)
        self.assertAlmostEqual(cx, 450 + int(self.tpl.shape[1] * 1.15) // 2, delta=8)

    def test_no_button_is_rejected(self):
        frame = np.full((900, 1300, 3), (150, 50, 180), dtype=np.uint8)
        self.assertIsNone(find_exit_button(frame, window_width=1300))


if __name__ == "__main__":
    unittest.main()
