import unittest
from unittest.mock import patch

import numpy as np

from whimbox.view_and_move import move


class JumpControllerTests(unittest.TestCase):
    def test_three_press_mode_waits_for_third_press_before_float(self):
        controller = move.JumpController()
        controller.needs_third_press = True
        with patch.object(move.itt, "key_press") as press:
            controller._start_double_jump()
            self.assertEqual(controller._jump_state, move.JumpState.PREPARE_THIRD_JUMP)
            self.assertEqual(controller.float_begin_time, 0)
            with patch.object(controller.prepare_third_jump_timer, "reached", return_value=True):
                controller.switch_jump()
            self.assertEqual(controller._jump_state, move.JumpState.THIRD_JUMP)
            self.assertGreater(controller.float_begin_time, 0)
            self.assertEqual(press.call_count, 2)

    def test_two_press_mode_still_enters_float_after_second_press(self):
        controller = move.JumpController()
        controller.needs_third_press = False
        with patch.object(move.itt, "key_press") as press:
            controller._start_double_jump()
            self.assertEqual(controller._jump_state, move.JumpState.DOUBLE_JUMP)
            self.assertGreater(controller.float_begin_time, 0)
            press.assert_called_once_with(move.keybind.KEYBIND_JUMP)

    def test_stopping_before_third_press_does_not_trigger_another_jump(self):
        controller = move.JumpController()
        controller.needs_third_press = True
        with patch.object(move.itt, "key_press") as press:
            controller._start_double_jump()
            controller.stop_jump()
            controller.switch_jump()
        self.assertEqual(press.call_count, 1)
        self.assertEqual(controller._jump_state, move.JumpState.IDLE)

    def test_probe_distinguishes_landing_after_two_presses(self):
        for lands_after_two in (False, True):
            with self.subTest(lands_after_two=lands_after_two):
                controller = move.JumpController()
                clock = [0.0]
                cancelled_float = [False]

                def move_mode():
                    if clock[0] < 0.01:
                        return move.MOVE_MODE_WALK
                    if lands_after_two and clock[0] >= 1.9:
                        return move.MOVE_MODE_WALK
                    if cancelled_float[0] and clock[0] >= 3.0:
                        return move.MOVE_MODE_WALK
                    return move.MOVE_MODE_JUMP

                with (
                    patch.object(move.time, "monotonic", side_effect=lambda: clock[0]),
                    patch.object(move.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)),
                    patch.object(move, "get_move_mode_in_game", side_effect=move_mode),
                    patch.object(move.itt, "key_down"),
                    patch.object(move.itt, "key_up"),
                    patch.object(move.itt, "key_press", side_effect=lambda _key: cancelled_float.__setitem__(0, True)) as press,
                    patch.object(controller, "_float_cancel_status", return_value="safe"),
                ):
                    self.assertTrue(controller.detect_third_press())
                self.assertIs(controller.needs_third_press, lands_after_two)
                self.assertEqual(press.call_count, 0 if lands_after_two else 1)

    def test_lightspot_uses_project_icon_on_supported_aspect_ratios(self):
        source = move.IconMovementSpotJump.raw_image
        for top_pad in (0, 120):
            with self.subTest(top_pad=top_pad):
                frame = np.pad(source, ((top_pad, 0), (0, 0), (0, 0)))
                self.assertTrue(move.lightspot_jump_ready(frame))
                self.assertFalse(move.lightspot_jump_ready(np.zeros_like(frame)))

    def test_float_cancel_waits_for_lightspot_to_clear(self):
        controller = move.JumpController()
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with (
            patch.object(move.itt, "capture", return_value=frame),
            patch.object(move, "crop", return_value=frame),
            patch.object(move, "get_move_mode_in_game", return_value=move.MOVE_MODE_JUMP),
            patch.object(move, "lightspot_jump_ready", side_effect=[True, True, False, False]) as detect,
            patch.object(move.time, "sleep"),
        ):
            self.assertEqual(controller._float_cancel_status(), "safe")
        self.assertEqual(detect.call_count, 4)

    def test_float_cancel_skips_press_when_lightspot_stays_active(self):
        controller = move.JumpController()
        controller._jump_state = move.JumpState.THIRD_JUMP
        controller.needs_third_press = True
        controller.float_begin_time = move.time.time() - 1
        with (
            patch.object(move, "get_move_mode_in_game", return_value=move.MOVE_MODE_JUMP),
            patch.object(controller, "_float_cancel_status", return_value="blocked"),
            patch.object(move.itt, "key_press") as press,
        ):
            controller.stop_jump()
        press.assert_not_called()
        self.assertEqual(controller._jump_state, move.JumpState.IDLE)

    def test_unstuck_jump_is_skipped_while_airborne(self):
        controller = move.JumpController()
        with (
            patch.object(move.time, "monotonic", side_effect=[0.0, 2.0]),
            patch.object(move.itt, "key_down") as key_down,
        ):
            self.assertFalse(controller.try_little_jump())
        key_down.assert_not_called()

    def test_unstuck_jump_requires_two_grounded_frames(self):
        controller = move.JumpController()
        with (
            patch.object(move.time, "monotonic", return_value=0.0),
            patch.object(move.time, "sleep"),
            patch.object(move, "get_move_mode_in_game", side_effect=[move.MOVE_MODE_WALK] * 2),
            patch.object(move.itt, "key_down") as key_down,
            patch.object(move.itt, "key_up") as key_up,
        ):
            self.assertTrue(controller.try_little_jump())
        key_down.assert_called_once_with(move.keybind.KEYBIND_JUMP)
        key_up.assert_called_once_with(move.keybind.KEYBIND_JUMP)

if __name__ == "__main__":
    unittest.main()
