"""Device selection for the shared OCR engine; callers serialize inference."""
import sys

import cv2
import onnxruntime as ort
from loguru import logger
from rapidocr import RapidOCR
from rapidocr.ch_ppocr_det.utils import DetPreProcess
from rapidocr.inference_engine.onnxruntime.main import ONNXRuntimeError


class _DetectionInput(DetPreProcess):
    """FastDeploy DBDetector geometry; keep RapidOCR's normalization and layout."""

    def resize(self, img):
        h, w = img.shape[:2]
        scale = min(1.0, self.limit_side_len / max(h, w))

        def align(length):
            # std::round rounds halves up for positive dimensions (unlike round).
            return max(32, (int(length * scale) + 16) // 32 * 32)

        size = align(w), align(h)
        return img if size == (w, h) else cv2.resize(img, size)


class _GameOCR(RapidOCR):
    def _initialize(self, cfg):
        super()._initialize(cfg)
        det = self.text_det
        preprocess = _DetectionInput(det.limit_side_len, "max", det.mean, det.std)
        # RapidOCR 3.4.1 otherwise chooses a new long-edge limit (960/1500/2000)
        # per call. Override only this detector instance, not the library.
        det.get_preprocess = lambda _max_wh: preprocess

    def preprocess_img(self, img):
        if self.use_det:
            # The detector alone resizes. Its postprocessor maps boxes to the
            # original ROI, which RapidOCR then crops for text recognition.
            return img, {}
        return super().preprocess_img(img)


class OcrEngine:
    def __init__(self, config_path):
        self.config_path = config_path
        self.engine = _GameOCR(config_path=config_path)
        self.gpu = None
        if sys.platform != "win32":
            reason = "非 Windows 平台"
        elif "DmlExecutionProvider" not in ort.get_available_providers():
            reason = "运行库未提供 DirectML"
        else:
            from whimbox.platform.windows.ocr_gpu import preferred_gpu

            try:
                gpu = preferred_gpu()
                if gpu is not None:
                    # Use ORT's public API and native dicts: RapidOCR 3.4.1
                    # passes DictConfig for dm_ep_cfg, causing silent CPU fallback.
                    for model in (self.engine.text_det, self.engine.text_rec):
                        session = model.session.session
                        session.disable_fallback()
                        session.set_providers([
                            ("DmlExecutionProvider", {"device_id": str(gpu.index)}),
                            "CPUExecutionProvider",
                        ])
                        if session.get_providers()[0] != "DmlExecutionProvider":
                            raise RuntimeError("ONNX Runtime 未启用 DirectML")
                    self.gpu = gpu
                    logger.info(f"OCR: DirectML / GPU {gpu.index} / {gpu.name}")
                    return
                reason = "没有符合条件的 DirectML 显卡"
            except Exception as exc:
                # set_providers may already have changed one of the two sessions.
                self.engine = _GameOCR(config_path=config_path)
                reason = f"DirectML 初始化失败: {exc}"
        logger.info(f"OCR: CPU / 4 线程 / {reason}")

    def _invoke(self, img, **kwargs):
        engine = self.engine
        prev_flags = (engine.use_det, engine.use_cls, engine.use_rec)
        try:
            return engine(img, **kwargs)
        finally:
            engine.use_det, engine.use_cls, engine.use_rec = prev_flags

    def __call__(self, img, **kwargs):
        try:
            return self._invoke(img, **kwargs)
        except ONNXRuntimeError as exc:
            if self.gpu is None:
                raise
            logger.warning(f"OCR: CPU / 4 线程 / {self.gpu.name} 推理失败，本次运行不再尝试 GPU: {exc}")
        self.engine = _GameOCR(config_path=self.config_path)
        self.gpu = None
        return self._invoke(img, **kwargs)
