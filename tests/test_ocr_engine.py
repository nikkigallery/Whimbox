import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from whimbox.api.ocr_engine import OcrEngine, ONNXRuntimeError, _DetectionInput


class OcrResizeTests(unittest.TestCase):
    def test_detection_input_size(self):
        pre = _DetectionInput(960, "max")
        for (w, h), expected in [
            ((205, 850), (192, 864)), ((1920, 1080), (960, 544)),
            ((1080, 1920), (544, 960)), ((480, 960), (480, 960)),
            ((80, 16), (96, 32)), ((3000, 12), (960, 32)),
        ]:
            with self.subTest(size=(w, h)):
                image = np.zeros((h, w, 3), dtype=np.uint8)
                self.assertEqual(pre.resize(image).shape[:2][::-1], expected)


class OcrDeviceTests(unittest.TestCase):
    @patch("whimbox.api.ocr_engine._GameOCR")
    @patch("whimbox.api.ocr_engine.ort.get_available_providers", return_value=["CPUExecutionProvider"])
    def test_no_directml_stays_on_cpu(self, _, factory):
        engine = OcrEngine("ocr.yaml")
        self.assertIsNone(engine.gpu)
        factory.assert_called_once_with(config_path="ocr.yaml")

    @unittest.skipUnless(sys.platform == "win32", "DirectML")
    @patch("whimbox.platform.windows.ocr_gpu.preferred_gpu")
    @patch("whimbox.api.ocr_engine.ort.get_available_providers", return_value=["DmlExecutionProvider"])
    @patch("whimbox.api.ocr_engine._GameOCR")
    def test_partial_gpu_initialization_rebuilds_cpu(self, factory, _, pick):
        pick.return_value = SimpleNamespace(index=1, name="test GPU")
        first, cpu = Mock(), Mock()
        first.text_det.session.session.get_providers.return_value = ["DmlExecutionProvider"]
        first.text_rec.session.session.get_providers.return_value = ["CPUExecutionProvider"]
        factory.side_effect = [first, cpu]
        engine = OcrEngine("ocr.yaml")
        self.assertIsNone(engine.gpu)
        self.assertIs(engine.engine, cpu)

    @patch("whimbox.api.ocr_engine._GameOCR")
    def test_failed_inference_retries_once_and_sticks_to_cpu(self, factory):
        engine = OcrEngine.__new__(OcrEngine)
        engine.config_path, engine.gpu = "ocr.yaml", SimpleNamespace(name="test GPU")
        engine.engine = Mock(side_effect=ONNXRuntimeError("device removed"))
        self.assertIs(engine("frame"), factory.return_value.return_value)
        engine("next frame")
        factory.assert_called_once()
        self.assertIsNone(engine.gpu)
        factory.return_value.side_effect = ONNXRuntimeError("CPU failure")
        with self.assertRaises(ONNXRuntimeError):
            engine("frame")
