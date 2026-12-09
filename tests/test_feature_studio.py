import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from whimbox.dev_tool.feature_studio import build_feature, match_saved_feature, save_png, validate_name
from whimbox.dev_tool import feature_studio


class FeatureStudioTests(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.image[100:120, 200:220] = (0, 255, 255)
        self.image[100:120, 220:240] = (255, 0, 0)
        self.roi = (195, 95, 50, 30)
        self.settings = {
            "H min": 20, "H max": 40,
            "S min": 200, "S max": 255,
            "V min": 200, "V max": 255,
            "Gray lower": 210, "Gray upper": 255,
        }

    def test_hsv_keeps_only_selected_original_pixels(self):
        feature, preview = build_feature(self.image, self.roi, "hsv", self.settings)
        self.assertTrue(np.array_equal(feature[105, 205], self.image[105, 205]))
        self.assertTrue(np.array_equal(feature[105, 225], [0, 0, 0]))
        self.assertEqual(int(preview[105, 205]), 255)
        self.assertEqual(int(preview[105, 225]), 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "IconTest.png"
            save_png(path, feature)
            self.assertGreater(match_saved_feature(path, self.image, "hsv", self.settings), 0.99)

    def test_gray_threshold_and_project_match(self):
        feature, _ = build_feature(self.image, self.roi, "gray", self.settings)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "IconTest.png"
            save_png(path, feature)
            self.assertEqual(cv2.imread(str(path)).shape, self.image.shape)
            self.assertGreater(match_saved_feature(path, self.image, "gray", self.settings), 0.99)
            with self.assertRaises(FileExistsError):
                save_png(path, feature)

    def test_invalid_name_rejected(self):
        with self.assertRaises(ValueError):
            validate_name("../IconTest")

    def test_area_output_and_input_share_exclusive_bounds_and_anchor(self):
        bounds = "(1919, 1079, 1920, 1080)"
        for height, anchor, y in [(1080, "CENTER", 1079), (1200, "CENTER", 1139),
                                  (1200, "BOTTOM_LEFT", 1199), (1200, "TOP_LEFT", 1079)]:
            shape = (height, 1920, 3)
            roi = feature_studio.roi_from_bounds(bounds, shape, anchor)
            self.assertEqual(roi, (1919, y, 1, 1))
            self.assertEqual(feature_studio.area_code("AreaTest", roi, shape, anchor),
                             f"AreaTest = Area(bounds={bounds}, anchor=ANCHOR_{anchor})")
        for invalid in ["1,2,3", "1,2,1,4", "0,0,1921,1080", "1.2,2,3,4"]:
            with self.assertRaises(ValueError):
                feature_studio.roi_from_bounds(invalid, self.image.shape, "TOP_LEFT")

    def test_live_match_uses_same_template_as_saved_feature(self):
        for mode in ("raw", "hsv", "gray"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                feature, _ = build_feature(self.image, self.roi, mode, self.settings)
                path = Path(folder) / "IconTest.png"
                save_png(path, feature)
                expected = match_saved_feature(path, self.image, mode, self.settings)
                with patch.object(feature_studio, "capture_game", return_value=self.image):
                    self.assertAlmostEqual(
                        feature_studio.match_live_feature(self.image, self.roi, mode, self.settings), expected
                    )

    def test_t_key_captures_again_without_replacing_or_saving_template(self):
        second_test_frame = np.zeros_like(self.image)
        with ExitStack() as stack:
            for method in ("namedWindow", "resizeWindow", "createTrackbar", "imshow", "destroyAllWindows"):
                stack.enter_context(patch.object(cv2, method))
            stack.enter_context(patch.object(cv2, "getWindowProperty", return_value=1))
            stack.enter_context(patch.object(cv2, "waitKey", side_effect=map(ord, "crhttq")))
            stack.enter_context(patch.object(sys, "argv", ["feature_studio"]))
            stack.enter_context(patch.object(feature_studio, "read_settings", return_value=self.settings))
            stack.enter_context(patch.object(feature_studio, "select_roi", return_value=self.roi))
            output = stack.enter_context(patch("builtins.print"))
            save = stack.enter_context(patch.object(feature_studio, "save_png"))
            capture = stack.enter_context(patch("whimbox.interaction.interaction_core.itt.capture",
                                                side_effect=[self.image, self.image, second_test_frame]))
            match = stack.enter_context(patch.object(feature_studio, "match_live_feature", wraps=feature_studio.match_live_feature))

            feature_studio.main()

        self.assertEqual(capture.call_count, 3)  # C 一次，T 各一次
        save.assert_called_once()  # 只有 C 写原图，T 不写文件
        self.assertEqual(match.call_count, 2)
        source = match.call_args_list[0].args[0]
        np.testing.assert_array_equal(source, self.image)
        for args, _ in match.call_args_list:
            self.assertIs(args[0], source)
            self.assertEqual(args[1:], (self.roi, "hsv", self.settings))
        output.assert_any_call("当前游戏画面匹配度：1.0000")
        output.assert_any_call("当前游戏画面匹配度：0.0000")

    def test_cropped_preview_zoom_and_pan_to_edges(self):
        viewport = feature_studio._RoiViewport(self.image)
        center = (viewport.preview_width // 2, viewport.preview_height // 2)
        before = viewport.image_point(*center)
        viewport.zoom_at(2, *center)
        self.assertEqual(viewport.image_point(*center), before)
        viewport.pan(-10000, -10000)
        self.assertEqual(viewport.image_point(viewport.preview_width - 1, viewport.preview_height - 1), (1919, 1079))
        viewport.reset()
        self.assertEqual(viewport.image_point(*center), before)

    def test_roi_dialog_maps_zoomed_panned_selection_back_to_source(self):
        mouse_callback = None

        def attach_callback(_title, callback):
            nonlocal mouse_callback
            mouse_callback = callback

        def select_then_confirm(_delay):
            for event, x, y, flags in (
                (cv2.EVENT_MOUSEWHEEL, 50, 40, 120 << 16),
                (cv2.EVENT_RBUTTONDOWN, 50, 40, 0),
                (cv2.EVENT_MOUSEMOVE, 40, 30, cv2.EVENT_FLAG_RBUTTON),
                (cv2.EVENT_RBUTTONUP, 40, 30, 0),
                (cv2.EVENT_LBUTTONDOWN, 10, 10, 0),
                (cv2.EVENT_LBUTTONUP, 20, 20, 0),
            ):
                mouse_callback(event, x, y, flags, None)
            return 13

        with (patch.object(cv2, "namedWindow") as window, patch.object(cv2, "resizeWindow"),
              patch.object(cv2, "imshow"), patch.object(cv2, "destroyWindow") as close,
              patch.object(cv2, "setMouseCallback", side_effect=attach_callback),
              patch.object(cv2, "getWindowProperty", return_value=1),
              patch.object(cv2, "waitKey", side_effect=select_then_confirm)):
            roi = feature_studio.select_roi(np.zeros((80, 100, 3), dtype=np.uint8))

        self.assertEqual(roi, (26, 24, 9, 9))
        self.assertEqual(window.call_args.args[1], cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        close.assert_called_once_with(window.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
