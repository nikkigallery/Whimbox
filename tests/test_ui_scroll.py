import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from whimbox.common.utils import ui_utils


class ScrollFindClickTests(unittest.TestCase):
    corner = (200, 300)
    inset = (150, 250)

    def simulate(self, start, target, can_scroll):
        pos = SimpleNamespace(x1=0, y1=0, x2=200, y2=300, anchor="TOP_LEFT")
        area = Mock(position=pos)
        stop = Event()
        pages = [np.eye(8, k=k, dtype=np.uint8) * 255 for k in (-2, 0, 2)]
        index, cursor = start, None
        attempts = []

        def move_to(point, *, anchor):
            nonlocal cursor
            self.assertEqual(anchor, pos.anchor)
            cursor = point

        def scroll(distance):
            nonlocal index
            attempts.append((cursor, distance))
            self.assertLessEqual(len(attempts), 12, "scrolling should terminate")
            if can_scroll(cursor, distance):
                index = min(len(pages) - 1, max(0, index - (1 if distance > 0 else -1)))

        with (
            patch.object(ui_utils, "get_current_stop_flag", return_value=stop),
            patch.object(ui_utils.time, "sleep"),
            patch.object(ui_utils, "itt") as interaction,
        ):
            interaction.move_to.side_effect = move_to
            interaction.middle_scroll.side_effect = scroll
            interaction.capture.side_effect = lambda **_: pages[index]
            interaction.ocr_and_detect_posi.side_effect = lambda *a, **kw: (
                {"目标": [1, 2, 3, 4]} if index == target else {}
            )
            found = ui_utils.scroll_find_click(area, "目标", scroll_distance=7)
        return found, attempts, area

    def test_scroll_to_top_retries_at_inset(self):
        found, attempts, area = self.simulate(2, 0, lambda point, _: point == self.inset)
        self.assertTrue(found)
        self.assertEqual(attempts[:3], [(self.corner, 15), (self.inset, 15), (self.inset, 15)])
        area.click.assert_called_once_with(target_box=[1, 2, 3, 4], offset=(0, 0))

    def test_scroll_down_retries_and_keeps_the_working_position(self):
        found, attempts, area = self.simulate(0, 2, lambda point, _: point == self.inset)
        self.assertTrue(found)
        self.assertEqual([entry for entry in attempts if entry[1] < 0], [
            (self.corner, -7), (self.inset, -7), (self.inset, -7),
        ])
        area.click.assert_called_once()

    def test_no_change_at_both_positions_stops_searching(self):
        found, attempts, area = self.simulate(0, None, lambda *_: False)
        self.assertFalse(found)
        self.assertEqual(attempts, [(self.corner, 15), (self.inset, 15), (self.corner, -7), (self.inset, -7)])
        area.click.assert_not_called()

    def test_stop_during_scroll_does_not_retry(self):
        pos = SimpleNamespace(x1=0, y1=0, x2=200, y2=300, anchor="TOP_LEFT")
        stop = Event()
        with patch.object(ui_utils.time, "sleep"), patch.object(ui_utils, "itt") as interaction:
            interaction.capture.return_value = np.eye(8, dtype=np.uint8)
            interaction.middle_scroll.side_effect = lambda _: stop.set()
            _, changed, _ = ui_utils._scroll_area(pos, 15, self.corner, stop)
        self.assertFalse(changed)
        interaction.move_to.assert_called_once_with(self.corner, anchor=pos.anchor)
        interaction.middle_scroll.assert_called_once_with(15)
