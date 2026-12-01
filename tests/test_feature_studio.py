import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from whimbox.dev_tool.feature_studio import build_feature, match_saved_feature, save_png, validate_name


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


if __name__ == "__main__":
    unittest.main()
