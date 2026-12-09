import unittest
from unittest.mock import Mock, patch

import numpy as np

from whimbox.common.cvars import ANCHOR_BOTTOM_RIGHT, ANCHOR_CENTER
from whimbox.common.utils.asset_utils import AnchorPosi
from whimbox.common.utils.img_utils import crop
from whimbox.interaction.interaction_core import itt
from whimbox.interaction.interaction_normal import InteractionNormal
from whimbox.ui.template.posi_manager import Area
from whimbox.ui.ui_assets import (
    AreaBigMapRegionSelect,
    AreaBlessHuanjingLevelsSelect,
    AreaDialog,
    AreaJihuaCostSelect,
    AreaShopItem,
    AreaShopMeauList,
)


class AreaClickCoordinatesTest(unittest.TestCase):
    def test_explicit_bounds_need_no_image(self):
        with patch.object(Area, "get_img_path", side_effect=AssertionError("unexpected image lookup")):
            area = Area("当前曲名", bounds=(248, 489, 825, 561), anchor=ANCHOR_CENTER, expand=True)
            self.assertEqual(area.name, "当前曲名")
            self.assertEqual(area.center_position(), [536.5, 525])
            self.assertEqual(area.position.anchor, ANCHOR_CENTER)
            self.assertTrue(area.position.expand)
            with self.assertRaises(ValueError):
                Area(bounds=(20, 30, 10, 40))

    def test_detected_box_clicks_the_pixels_from_the_cropped_frame(self):
        positions = [area.position for area in (
            AreaShopMeauList, AreaShopItem, AreaDialog, AreaBigMapRegionSelect,
            AreaBlessHuanjingLevelsSelect, AreaJihuaCostSelect,
        )] + [
            AnchorPosi(900, 700, 1000, 800, anchor=ANCHOR_CENTER, expand=True),
            AnchorPosi(900, 700, 1000, 800, anchor=ANCHOR_BOTTOM_RIGHT, expand=True),
        ]
        interaction = object.__new__(InteractionNormal)
        interaction.hwnd_handler = Mock()
        interaction._input = Mock()
        interaction._wm = Mock()
        interaction._wm.client_to_screen.side_effect = lambda _, x, y: (x, y)

        for width, height in ((1920, 1080), (1920, 1200), (2560, 1600)):
            interaction._wm.get_window_size.return_value = (width, height)
            # 每个像素保存自己的坐标，便于从实际裁剪结果反查点击位置。
            scale = width / 1920
            frame = np.indices((int(1920 / width * height), 1920), dtype=np.int32).transpose(1, 2, 0)
            for index, position in enumerate(positions):
                with self.subTest(width=width, height=height, area=index):
                    expected_y, expected_x = crop(frame, position, copy=False)[13, 12]
                    with patch.object(itt, "move_and_click") as click:
                        position.click(target_box=(5, 5, 15, 15), offset=(2, 3))
                    (x, y), = click.call_args.args
                    interaction.move_to(x, y, **click.call_args.kwargs)
                    self.assertEqual(interaction._input.mouse_set_pos.call_args.args,
                                     (int(expected_x * scale), int(expected_y * scale)))

    def test_move_and_drag_use_current_client_size_without_a_new_capture(self):
        interaction = object.__new__(InteractionNormal)
        interaction.hwnd_handler = Mock()
        interaction._input = Mock()
        interaction._wm = Mock()
        interaction._wm.get_window_size.side_effect = [(2560, 1440), (1920, 1080), (1920, 1200), (0, 0)]
        interaction._wm.client_to_screen.side_effect = lambda _, x, y: (100 + x, 50 + y)
        interaction.move_to(960, 540)
        interaction._input.mouse_set_pos.assert_called_with(1380, 770)
        interaction.move_to(960, 540)
        interaction._input.mouse_set_pos.assert_called_with(1060, 590)
        with patch.object(interaction, "smooth_move_absolute") as drag:
            interaction.move_to(960, 540, anchor=ANCHOR_CENTER, smooth=True)
            drag.assert_called_once_with(1060, 650, duration=0.2)
        with self.assertRaises(RuntimeError):
            interaction.move_to(960, 540)
        self.assertEqual(interaction._input.mouse_set_pos.call_count, 2)

    def test_plain_click_in_expanded_area_keeps_original_anchor(self):
        position = AnchorPosi(900, 700, 1000, 800, anchor=ANCHOR_CENTER, expand=True)
        with patch.object(itt, "move_and_click") as click:
            position.click(offset=(2, 3))
        click.assert_called_once_with((952, 753), anchor=ANCHOR_CENTER)
