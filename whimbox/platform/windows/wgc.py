"""Demand-driven Windows.Graphics.Capture. WinRT objects stay on one MTA thread."""
import asyncio
import atexit
import ctypes
import queue
import threading
import time
from concurrent.futures import Future
from contextlib import ExitStack
from ctypes import wintypes

import numpy as np
import win32gui


_mta_lock = threading.Lock()
_mta_cookie = ctypes.c_void_p()


def _ensure_process_mta():
    # WGC/Direct3D may finish asynchronous cleanup after the worker releases
    # the last session. Keep the apartment (not the device/frame pool) alive.
    with _mta_lock:
        if not _mta_cookie.value:
            hr = ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(_mta_cookie))
            if hr < 0:
                raise OSError(f"CoIncrementMTAUsage: {hr:#x}")


@atexit.register
def _release_process_mta():
    if _mta_cookie.value:
        ctypes.windll.ole32.CoDecrementMTAUsage(_mta_cookie)
        _mta_cookie.value = None


class FrameGeometryMismatch(ValueError):
    """A new WGC frame cannot yet be mapped to the live client rectangle."""


def client_slice(size, client, origins):
    """Only crop when a physical window rectangle agrees with WGC's frame size."""
    width, height = size
    x, y, right, bottom = client
    cw, ch = right - x, bottom - y
    if cw <= 0 or ch <= 0:
        raise ValueError("empty client area")
    if (cw, ch) == size:
        return slice(0, ch), slice(0, cw)
    for left, top, r, b in origins:
        if (r - left, b - top) != size:
            continue
        dx, dy = x - left, y - top
        if 0 <= dx <= width - cw and 0 <= dy <= height - ch:
            return slice(dy, dy + ch), slice(dx, dx + cw)
    raise FrameGeometryMismatch(f"WGC size {size} does not match window/client geometry")


def _client_slice(hwnd, size):
    l, t, r, b = win32gui.GetClientRect(hwnd)
    client = (*win32gui.ClientToScreen(hwnd, (l, t)), *win32gui.ClientToScreen(hwnd, (r, b)))
    rect = wintypes.RECT()
    origins = []
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)
    ) == 0:  # DWMWA_EXTENDED_FRAME_BOUNDS excludes the invisible resize border.
        origins.append((rect.left, rect.top, rect.right, rect.bottom))
    origins.append(win32gui.GetWindowRect(hwnd))
    return client_slice(size, client, origins)


class WindowSession:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self._resources = ExitStack()
        self._com = False
        try:
            _ensure_process_mta()
            hr = ctypes.windll.combase.RoInitialize(1)  # RO_INIT_MULTITHREADED
            if hr < 0:
                raise OSError(f"RoInitialize: {hr:#x}")
            self._com = True
            from winrt.windows.graphics.capture import Direct3D11CaptureFramePool, GraphicsCaptureSession
            from winrt.windows.graphics.capture.interop import create_for_window
            from winrt.windows.graphics.directx import DirectXPixelFormat
            from winrt.windows.graphics.directx.direct3d11.interop import create_direct3d11_device

            if not GraphicsCaptureSession.is_supported():
                raise OSError("WGC not supported")
            self.device = create_direct3d11_device()
            self._resources.callback(self.device.close)
            self.format = DirectXPixelFormat.B8_G8_R8_A8_UINT_NORMALIZED
            self.item = create_for_window(hwnd)
            size = self.item.size
            self.size = size.width, size.height
            self.pool = Direct3D11CaptureFramePool.create_free_threaded(self.device, self.format, 2, size)
            self._resources.callback(self.pool.close)
            self.session = self.pool.create_capture_session(self.item)
            self._resources.callback(self.session.close)
            for option in ("is_cursor_capture_enabled", "is_border_required"):
                try:
                    setattr(self.session, option, False)
                except (AttributeError, OSError, RuntimeError):
                    pass  # Optional on older Windows builds.
            self.session.start_capture()
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            self._resources.close()
        finally:
            # Release all projected COM references while their apartment still exists.
            self.session = self.pool = self.item = self.device = None
            if self._com:
                self._com = False
                ctypes.windll.combase.RoUninitialize()

    def read(self, loop):
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline:
            frame = self.pool.try_get_next_frame()
            if frame is None:
                time.sleep(0.004)
                continue
            try:
                newer = self.pool.try_get_next_frame()
                if newer is not None:
                    frame.close()
                    frame = newer
                size = frame.content_size
                dimensions = size.width, size.height
                if min(dimensions) <= 0:
                    raise ValueError("empty WGC frame")
                if dimensions == self.size:
                    ys, xs = _client_slice(self.hwnd, dimensions)
                    return loop.run_until_complete(self._pixels(frame, ys, xs))
            finally:
                frame.close()
            # A frame which announces a resize may still have the old backing surface.
            self.pool.recreate(self.device, self.format, 2, size)
            self.size = dimensions
        raise TimeoutError("no new WGC frame")

    @staticmethod
    async def _pixels(frame, ys, xs):
        from winrt.windows.graphics.imaging import BitmapBufferAccessMode, SoftwareBitmap

        bitmap = await SoftwareBitmap.create_copy_from_surface_async(frame.surface)
        try:
            with bitmap.lock_buffer(BitmapBufferAccessMode.READ) as buf:
                plane = buf.get_plane_description(0)
                with buf.create_reference() as ref:
                    image = np.ndarray((plane.height, plane.width, 4), np.uint8, buffer=ref,
                                       offset=plane.start_index, strides=(plane.stride, 4, 1))
                    # Only the client pixels escape the lifetime of the mapped bitmap.
                    return image[ys, xs].copy()
        finally:
            bitmap.close()


class CaptureWorker:
    """Process RPC/task-thread requests serially. Idle workers release the GPU session."""
    def __init__(self, factory=WindowSession, idle=2.0):
        self._factory = factory
        self._idle = idle
        self._requests = queue.Queue(maxsize=1)
        self._thread = threading.Thread(target=self._run, name="whimbox-wgc", daemon=True)
        self._thread.start()
        atexit.register(self.close)  # LIFO: stop workers before releasing the MTA.

    def read(self, key):
        result = Future()
        self._requests.put_nowait((key, result))
        try:
            return result.result(timeout=2)
        except TimeoutError:
            result.cancel()
            raise

    def close(self):
        if not self._thread.is_alive():
            return
        self._requests.put(None, timeout=0.5)
        self._thread.join(timeout=3)
        if not self._thread.is_alive():
            atexit.unregister(self.close)

    def _run(self):
        loop = asyncio.new_event_loop()
        session = key = None
        try:
            while True:
                try:
                    req = self._requests.get(timeout=self._idle if session else None)
                except queue.Empty:
                    session.close()
                    session = key = None
                    continue
                if req is None:
                    break
                target, result = req
                if not result.set_running_or_notify_cancel():
                    continue
                try:
                    if target != key:
                        if session:
                            session.close()
                            session = key = None
                        session = self._factory(target[0])
                        key = target
                    result.set_result(session.read(loop))
                except FrameGeometryMismatch as exc:
                    # The session is healthy; the next frame may announce the new size.
                    result.set_exception(exc)
                except Exception as exc:
                    if session:
                        session.close()
                        session = key = None
                    result.set_exception(exc)
        finally:
            if session:
                session.close()
            loop.close()
