import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from whimbox.common.utils import ui_utils
from whimbox.ui.ui_assets import AreaZxxyScore


def _make_band(height=510, width=205):
    return np.zeros((height, width, 3), dtype=np.uint8)


def _draw_pointer(band, center_y, rel_x=18):
    # Gold outer ring + white inner core inside pointer_col (band[:, 88:133])
    px = 88 + rel_x
    cv2.rectangle(band, (px - 11, center_y - 11), (px + 11, center_y + 11), (40, 200, 240), -1)
    cv2.rectangle(band, (px - 6, center_y - 6), (px + 6, center_y + 6), (255, 255, 255), -1)


def _draw_lit_slot(band, slot_index):
    # slot 0..4 from top to bottom inside track_col (band[:, 133:])
    slot_h = band.shape[0] // 5
    cy = slot_index * slot_h + slot_h // 2
    cv2.rectangle(band, (148, cy - 14), (178, cy + 14), (40, 200, 240), -1)


class DailyScoreTests(unittest.TestCase):
    def test_locate_score_pointer_y_finds_unique_star(self):
        band = _make_band()
        self.assertIsNone(ui_utils._locate_score_pointer_y(band[:, 88:133]))
        _draw_pointer(band, 220)
        y = ui_utils._locate_score_pointer_y(band[:, 88:133])
        self.assertIsNotNone(y)
        self.assertAlmostEqual(y, 220, delta=2)

    def test_active_milestone_y_and_unlit_track(self):
        band = _make_band()
        self.assertTrue(ui_utils._reward_track_unlit(band[:, 133:]))
        self.assertIsNone(ui_utils._active_milestone_y(band[:, 133:]))

        _draw_lit_slot(band, 2)  # 300 分槽位
        _draw_lit_slot(band, 4)  # 100 分槽位
        self.assertFalse(ui_utils._reward_track_unlit(band[:, 133:]))
        y = ui_utils._active_milestone_y(band[:, 133:])
        self.assertIsNotNone(y)
        self.assertAlmostEqual(y, 2 * (510 // 5) + (510 // 10), delta=3)

    def test_extract_daily_score_pointer_fallback_to_color_crop(self):
        band = _make_band()
        _draw_pointer(band, 350)
        _draw_lit_slot(band, 3)
        # Put bright non-white text pixels inside score_col around y=350 so glyph mask is empty,
        # forcing fallback to color crop pure-rec OCR.
        cv2.rectangle(band, (20, 342), (70, 358), (120, 120, 120), -1)

        fake_ocr = Mock()
        fake_ocr.get_all_texts.return_value = "200"
        score = ui_utils._extract_daily_score_from_band(band, fake_ocr)
        self.assertEqual(score, 200)
        _, kwargs = fake_ocr.get_all_texts.call_args
        self.assertEqual(kwargs, {"mode": 1, "use_det": False, "use_cls": False, "use_rec": True})

    def test_extract_daily_score_uses_milestone_and_column_fallbacks(self):
        band = _make_band()
        _draw_lit_slot(band, 2)
        track_y = 2 * (510 // 5) + (510 // 10)
        cv2.rectangle(band, (20, track_y - 8), (70, track_y + 8), (255, 255, 255), -1)
        fake_ocr = Mock()
        fake_ocr.get_all_texts.side_effect = ["", "300"]
        self.assertEqual(ui_utils._extract_daily_score_from_band(band, fake_ocr), 300)

        # When both pointer and track fail, column OCR fallback finds unique score
        fake_ocr2 = Mock()
        fake_ocr2.get_all_texts.side_effect = ["", "", ["500", "其他"]]
        self.assertEqual(ui_utils._extract_daily_score_from_band(band, fake_ocr2), 500)

    def test_extract_daily_score_returns_zero_only_when_track_unlit(self):
        band = _make_band()
        fake_ocr = Mock()
        fake_ocr.get_all_texts.return_value = []
        self.assertEqual(ui_utils._extract_daily_score_from_band(band, fake_ocr), 0)

        # If track has lit gold slot, empty OCR must NOT be treated as 0 (nor 500)
        _draw_lit_slot(band, 4)
        fake_ocr2 = Mock()
        fake_ocr2.get_all_texts.return_value = []
        self.assertIsNone(ui_utils._extract_daily_score_from_band(band, fake_ocr2))

    def test_get_daily_score_requires_two_matching_frames(self):
        band1 = _make_band()
        band2 = _make_band()
        band3 = _make_band()
        with (
            patch.object(ui_utils.itt, "capture", side_effect=[band1, band2, band3]),
            patch.object(ui_utils, "_extract_daily_score_from_band", side_effect=[300, 400, 400]),
            patch.object(ui_utils.time, "sleep"),
        ):
            self.assertEqual(ui_utils.get_daily_score(AreaZxxyScore), 400)


if __name__ == "__main__":
    unittest.main()
