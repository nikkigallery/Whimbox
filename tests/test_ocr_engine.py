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

    def test_call_restores_use_flags_after_override_and_exception(self):
        engine = OcrEngine.__new__(OcrEngine)
        engine.config_path, engine.gpu = "ocr.yaml", None

        class FakeEngine:
            def __init__(self):
                self.use_det = True
                self.use_cls = False
                self.use_rec = True
                self.should_fail = False

            def __call__(self, img, use_det=None, use_cls=None, use_rec=None, **_kwargs):
                if use_det is not None:
                    self.use_det = use_det
                if use_cls is not None:
                    self.use_cls = use_cls
                if use_rec is not None:
                    self.use_rec = use_rec
                if self.should_fail:
                    raise RuntimeError("boom")
                return "ok"

        fake = FakeEngine()
        engine.engine = fake

        self.assertEqual(engine("frame", use_det=False, use_cls=True, use_rec=True), "ok")
        self.assertEqual((fake.use_det, fake.use_cls, fake.use_rec), (True, False, True))

        fake.should_fail = True
        with self.assertRaises(RuntimeError):
            engine("frame", use_det=False, use_cls=True, use_rec=False)
        self.assertEqual((fake.use_det, fake.use_cls, fake.use_rec), (True, False, True))


class RapidOcrDetectAndOcrTests(unittest.TestCase):
    def test_detect_and_ocr_handles_missing_boxes_and_passes_det_rec_flags(self):
        from whimbox.api.ocr_rapid import RapidOcr

        instance = RapidOcr.__new__(RapidOcr)
        instance.analyze = Mock(return_value=SimpleNamespace(txts=("1",)))

        result = instance.detect_and_ocr(np.zeros((10, 10, 3), dtype=np.uint8))

        self.assertEqual(result, {})
        instance.analyze.assert_called_once()
        _, kwargs = instance.analyze.call_args
        self.assertEqual(kwargs, {"use_det": True, "use_rec": True})
