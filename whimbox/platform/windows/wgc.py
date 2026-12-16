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
from loguru import logger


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
        self._frame_lock = threading.Lock()
        self._frame_ready = threading.Event()
        self._closed = False
        self._latest_frame = None
        self._token = None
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
            self._resources.callback(self._clear_latest_frame)
            # Drain arriving frames continuously so the 2-buffer pool never fills with stale frames
            # while the caller sleeps between captures.
            self._token = self.pool.add_frame_arrived(self._on_frame_arrived)
            self._resources.callback(self._detach_frame_arrived)
            self.session = self.pool.create_capture_session(self.item)
            self._resources.callback(self.session.close)
            self._resources.callback(self._mark_closed)
            for option in ("is_cursor_capture_enabled", "is_border_required"):
                try:
                    setattr(self.session, option, False)
                except (AttributeError, OSError, RuntimeError) as exc:
                    if option == "is_border_required":
                        logger.debug(f"WGC 无法关闭窗口边框（常见于 Win10 或系统隐私设置限制）: {exc}")
            self.session.start_capture()
        except BaseException:
            self.close()
            raise

    def _mark_closed(self):
        with self._frame_lock:
            self._closed = True
            self._frame_ready.set()

    def _detach_frame_arrived(self):
        if self._token is not None and self.pool is not None:
            token = self._token
            self._token = None
            try:
                self.pool.remove_frame_arrived(token)
            except Exception:
                pass

    def _clear_latest_frame(self):
        with self._frame_lock:
            if self._latest_frame is not None:
                self._latest_frame.close()
                self._latest_frame = None
            self._frame_ready.clear()

    def _drain_pool_locked(self, pool):
        updated = False
        while True:
            try:
                newer = pool.try_get_next_frame()
            except Exception:
                break
            if newer is None:
                break
            if self._latest_frame is not None:
                self._latest_frame.close()
            self._latest_frame = newer
            updated = True
        return updated

    def _on_frame_arrived(self, sender, _args):
        with self._frame_lock:
            if self._closed:
                return
            if self._drain_pool_locked(sender):
                self._frame_ready.set()

    def _take_latest_frame(self):
        with self._frame_lock:
            if not self._closed and self.pool is not None:
                self._drain_pool_locked(self.pool)
            frame = self._latest_frame
            self._latest_frame = None
            self._frame_ready.clear()
            return frame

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
        while True:
            frame = self._take_latest_frame()
            if frame is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("no new WGC frame")
                self._frame_ready.wait(timeout=remaining)
                continue
            try:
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
            with self._frame_lock:
                if self._latest_frame is not None:
                    self._latest_frame.close()
                    self._latest_frame = None
                self._frame_ready.clear()
                self.pool.recreate(self.device, self.format, 2, size)
                self.size = dimensions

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
