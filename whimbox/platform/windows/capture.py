"""Windows client-area capture: persistent WGC, with a PrintWindow fallback."""
from __future__ import annotations

import ctypes
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Optional

import numpy as np
import win32gui
from loguru import logger

from whimbox.config.config import global_config
from whimbox.core.interfaces import CaptureManager


class WindowsCaptureManager(CaptureManager):
    def __init__(self):
        self._lock = threading.Lock()
        self._worker = None
        self._key = None
        self._retry_at = 0.0
        self._backend = None
        self._env_backend = os.getenv("WHIMBOX_CAPTURE_BACKEND", "").strip().lower()

    def _prefer_printwindow(self) -> bool:
        if self._env_backend:
            return self._env_backend == "printwindow"
        configured = global_config.get("Whimbox", "capture_backend", "")
        return "printwindow" in str(configured).lower()

    def capture_window(self, native_handle: Any, pid: Optional[int]) -> Optional[np.ndarray]:
        hwnd = native_handle or 0
        if not hwnd or not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
            return None
        with self._lock:
            return self._capture_locked((hwnd, pid))

    @contextmanager
    def resize_probe(self, hwnd, pid):
        # A background screenshot must not turn a transitional frame into a 30s cooldown.
        with self._lock:
            yield lambda: self._capture_locked((hwnd, pid), resizing=True)

    def _capture_locked(self, key, *, resizing=False):
        if key != self._key:
            self._key, self._backend, self._retry_at = key, None, 0.0
        if self._prefer_printwindow():
            if self._worker is not None:
                self._worker.close()
                self._worker = None
            self._retry_at = 0.0
            if self._backend != "printwindow":
                logger.info("奇想盒截图方式: PrintWindow")
            self._backend = "printwindow"
            return self._print_window(key[0])
        if time.monotonic() >= self._retry_at:
            try:
                if self._worker is None:
                    from .wgc import CaptureWorker
                    self._worker = CaptureWorker()
                frame = self._worker.read(key)
                if self._backend != "wgc":
                    logger.info("奇想盒截图方式: WGC")
                self._backend = "wgc"
                return frame
            except Exception as exc:
                if resizing and isinstance(exc, (ValueError, TimeoutError)):
                    raise
                self._retry_at = time.monotonic() + 30
                if self._backend != "printwindow":
                    logger.warning(f"WGC 截图不可用，回退 PrintWindow: {type(exc).__name__}: {exc}")
        self._backend = "printwindow"
        return self._print_window(key[0])

    def close(self):
        with self._lock:
            if self._worker:
                self._worker.close()
                self._worker = None

    @staticmethod
    def _print_window(hwnd):
        hdc_window = dc = bmp = old = None
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            width = right - left
            height = bottom - top
            if width <= 0 or height <= 0:
                return None

            hdc_window = win32gui.GetWindowDC(hwnd)
            dc = win32gui.CreateCompatibleDC(hdc_window)
            bmp = win32gui.CreateCompatibleBitmap(hdc_window, width, height)
            old = win32gui.SelectObject(dc, bmp)

            if not ctypes.windll.user32.PrintWindow(
                ctypes.c_void_p(hwnd), ctypes.c_void_p(dc), 3
            ):
                return None

            img = np.empty((height, width, 4), dtype=np.uint8)
            n = ctypes.windll.gdi32.GetBitmapBits(
                ctypes.c_void_p(int(bmp)), img.nbytes, ctypes.c_void_p(img.ctypes.data)
            )
            return img if n == img.nbytes else None
        except Exception:
            return None
        finally:
            if old:
                win32gui.SelectObject(dc, old)
            if bmp:
                win32gui.DeleteObject(bmp)
            if dc:
                win32gui.DeleteDC(dc)
            if hdc_window:
                win32gui.ReleaseDC(hwnd, hdc_window)
