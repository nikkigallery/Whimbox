"""Tests for the background cursor guard used by the shuttle-adventure loop.

The thresholds come from the 2026-12-02 measurement: the mini-game teleports
the global cursor to the client-area centre once per round at >300 000 px/s.
"""
from __future__ import annotations

import unittest

from whimbox.interaction.bg_cursor_guard import (
    HIT_RADIUS_PX,
    looks_like_teleport,
)

CENTER = (1910, 441)


class TestLooksLikeTeleport(unittest.TestCase):
    def test_game_teleport_from_far_away(self):
        # Measured: (379,320) -> (1910,441) inside one 4 ms sample.
        self.assertTrue(
            looks_like_teleport((379, 320), (1910, 441), 0.004, CENTER)
        )

    def test_game_teleport_of_small_distance(self):
        # 369 px happened in the real log when the user was already close.
        self.assertTrue(
            looks_like_teleport((1592, 628), (1910, 441), 0.004, CENTER)
        )

    def test_human_move_is_ignored(self):
        # 24 px in 4 ms is a fast hand flick, not a teleport.
        self.assertFalse(
            looks_like_teleport((1886, 441), (1910, 441), 0.004, CENTER)
        )

    def test_slow_human_drag_across_screen(self):
        # 600 px in 0.5 s = 1200 px/s, well under the threshold.
        self.assertFalse(
            looks_like_teleport((1310, 441), (1910, 441), 0.5, CENTER)
        )

    def test_large_move_ending_away_from_center(self):
        # Even a teleport-sized jump is ignored when the landing point is not
        # the client centre (e.g. the user dragged a window).
        self.assertFalse(
            looks_like_teleport((100, 100), (700, 700), 0.004, CENTER)
        )

    def test_gil_stall_uses_speed_not_fixed_distance(self):
        # 20 ms delayed sample with a 1200 px jump = 60 000 px/s -> still caught.
        self.assertTrue(
            looks_like_teleport((700, 441), (1910, 441), 0.020, CENTER)
        )

    def test_gil_stall_below_speed_threshold_is_dropped(self):
        # 50 ms is long enough that a fast hand could cover 800 px; we accept a
        # missed restore rather than yanking the user's pointer.
        self.assertFalse(
            looks_like_teleport((1110, 441), (1910, 441), 0.050, CENTER)
        )

    def test_hit_radius_boundary(self):
        inside = 1910 + HIT_RADIUS_PX
        outside = 1910 + HIT_RADIUS_PX + 5
        self.assertTrue(looks_like_teleport((inside - 600, 441), (inside, 441), 0.004, CENTER))
        self.assertFalse(
            looks_like_teleport((outside - 600, 441), (outside, 441), 0.004, CENTER)
        )


if __name__ == "__main__":
    unittest.main()
