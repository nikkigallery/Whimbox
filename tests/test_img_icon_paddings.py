import unittest
from unittest.mock import patch

import numpy as np

from whimbox.common.cvars import ANCHOR_BOTTOM_LEFT, ANCHOR_TOP_CENTER, IMG_RATE
from whimbox.common.utils.asset_utils import AnchorPosi
from whimbox.common.utils.img_utils import crop
from whimbox.interaction.interaction_core import itt
from whimbox.ui.page_assets import page_photo
from whimbox.ui.template.img_manager import ImgIcon
from whimbox.ui.ui_assets import IconPhotoFeature


def bounds(position):
    return position.x1, position.y1, position.x2, position.y2


class ImgIconPaddingsTests(unittest.TestCase):
    def test_automatic_bounds_expand_without_resizing_template(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frame[40:50, 30:45] = 255
        with patch("whimbox.ui.template.img_manager.cv2.imread", return_value=frame):
            default = ImgIcon(path="test.png", name="default", anchor=ANCHOR_TOP_CENTER)
            padded = ImgIcon(path="test.png", name="padded", anchor=ANCHOR_TOP_CENTER, paddings=20)
            self.assertEqual(bounds(default.cap_posi), (30, 40, 45, 50))
            self.assertEqual(bounds(padded.cap_posi), (10, 20, 65, 70))
            self.assertEqual(bounds(padded.bbg_posi), bounds(default.bbg_posi))
            self.assertEqual(padded.cap_posi.anchor, ANCHOR_TOP_CENTER)
            np.testing.assert_array_equal(padded.image, default.image)

    def test_asymmetric_paddings_keep_original_center_and_anchor(self):
        region = AnchorPosi(50, 60, 70, 80, anchor=ANCHOR_BOTTOM_LEFT, expand=True)
        with patch("whimbox.ui.template.img_manager.cv2.imread", return_value=np.zeros((10, 10, 3), dtype=np.uint8)):
            padded = ImgIcon(path="test.png", name="padded", cap_posi=region, paddings=(1, 2, 3, 4))
            self.assertEqual(bounds(padded.cap_posi), (49, 58, 73, 84))
            self.assertEqual(bounds(region), (50, 60, 70, 80))
            self.assertEqual(padded.cap_center_position_xy, region.get_center())
            self.assertEqual(padded.cap_posi.anchor, region.anchor)
            self.assertTrue(padded.cap_posi.expand)

    def test_photo_page_uses_padded_search_area(self):
        icon = IconPhotoFeature
        frame = np.roll(icon.raw_image, (12, 12), axis=(0, 1))
        unpadded_rate = itt.get_img_existence(icon, cap=crop(frame, icon.bbg_posi), ret_mode=IMG_RATE)
        self.assertLess(unpadded_rate, icon.threshold)
        self.assertTrue(page_photo.is_current_page(itt, cap=frame))
        with patch.object(itt, "capture", side_effect=lambda anchor_posi: crop(frame, anchor_posi)) as capture:
            self.assertTrue(itt.get_img_existence(icon))
        capture.assert_called_once_with(anchor_posi=icon.cap_posi)

    def test_invalid_paddings(self):
        for value in (-1, (0, 1), (0, 1, -2, 3)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ImgIcon(path="test.png", name="invalid", paddings=value)
