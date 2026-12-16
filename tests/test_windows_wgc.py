import os
import sys
import time
import unittest
from unittest.mock import Mock, patch

if sys.platform == "win32":
    from whimbox.platform.windows.capture import WindowsCaptureManager
    from whimbox.platform.windows.wgc import CaptureWorker, WindowSession, client_slice


@unittest.skipUnless(sys.platform == "win32", "Windows capture")
class WgcTests(unittest.TestCase):
    def test_client_geometry(self):
        # Window on a secondary monitor left of the primary, including title bar.
        self.assertEqual(client_slice((1000, 750), (-999, 60, -1, 772),
                                      [(-1000, 23, 0, 773)]),
                         (slice(37, 749), slice(1, 999)))
        with self.assertRaises(ValueError):
            client_slice((800, 600), (0, 0, 790, 580), [(0, 0, 999, 750)])

    def test_session_reuse_switch_idle_and_close(self):
        sessions = []

        def make(hwnd):
            session = Mock()
            session.read.return_value = hwnd
            sessions.append(session)
            return session

        worker = CaptureWorker(make, idle=0.08)
        try:
            for hwnd in (1, 1, 2):
                self.assertEqual(worker.read((hwnd, 10)), hwnd)
            self.assertEqual(len(sessions), 2)
            sessions[0].close.assert_called_once()
            deadline = time.monotonic() + 1
            while not sessions[-1].close.called and time.monotonic() < deadline:
                time.sleep(0.01)
            sessions[-1].close.assert_called_once()
            self.assertEqual(worker.read((2, 10)), 2)
            self.assertEqual(len(sessions), 3)
        finally:
            worker.close()
        sessions[-1].close.assert_called_once()

    @patch("whimbox.platform.windows.capture.win32gui.IsIconic", return_value=False)
    @patch("whimbox.platform.windows.capture.win32gui.IsWindow", return_value=True)
    def test_fallback_cooldown_and_recovery(self, valid, minimized):
        with patch.dict(os.environ, WHIMBOX_CAPTURE_BACKEND="auto"):
            manager = WindowsCaptureManager()
        self.addCleanup(manager.close)
        manager._worker = Mock()
        manager._worker.read.side_effect = [OSError("test"), "wgc"]
        with patch.object(manager, "_print_window", return_value="legacy") as legacy:
            self.assertEqual(manager.capture_window(1, 10), "legacy")
            self.assertEqual(manager.capture_window(1, 10), "legacy")
            manager._retry_at = 0
            self.assertEqual(manager.capture_window(1, 10), "wgc")
            minimized.return_value = True
            self.assertIsNone(manager.capture_window(1, 10))
            self.assertEqual(legacy.call_count, 2)
            self.assertEqual(manager._worker.read.call_count, 2)

    def test_resize_geometry_error_does_not_start_printwindow_cooldown(self):
        with patch.dict(os.environ, WHIMBOX_CAPTURE_BACKEND="auto"):
            manager = WindowsCaptureManager()
        self.addCleanup(manager.close)
        manager._worker = Mock()
        manager._worker.read.side_effect = [ValueError("geometry"), "fresh"]
        with patch.object(manager, "_print_window") as legacy, manager.resize_probe(1, 10) as read:
            with self.assertRaises(ValueError):
                read()
            self.assertEqual(manager._retry_at, 0)
            self.assertEqual(read(), "fresh")
            legacy.assert_not_called()

    def test_forced_printwindow_is_kept_for_resize(self):
        with patch.dict(os.environ, WHIMBOX_CAPTURE_BACKEND="printwindow"):
            manager = WindowsCaptureManager()
        with patch.object(manager, "_print_window", return_value="legacy"), manager.resize_probe(1, 10) as read:
            self.assertEqual(read(), "legacy")
            self.assertIsNone(manager._worker)

    @patch("whimbox.platform.windows.capture.win32gui.IsIconic", return_value=False)
    @patch("whimbox.platform.windows.capture.win32gui.IsWindow", return_value=True)
    def test_config_runtime_switch_between_wgc_and_printwindow(self, valid, minimized):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WHIMBOX_CAPTURE_BACKEND", None)
            manager = WindowsCaptureManager()
        self.addCleanup(manager.close)
        worker = Mock()
        worker.read.return_value = "wgc"
        manager._worker = worker

        backend_value = {"val": "WGC（推荐）"}
        with patch("whimbox.platform.windows.capture.global_config.get",
                   side_effect=lambda *_args, **_kwargs: backend_value["val"]), \
             patch.object(manager, "_print_window", return_value="legacy") as legacy:
            self.assertEqual(manager.capture_window(1, 10), "wgc")
            self.assertIs(manager._worker, worker)

            backend_value["val"] = "PrintWindow（兼容无黄框）"
            self.assertEqual(manager.capture_window(1, 10), "legacy")
            worker.close.assert_called_once()
            self.assertIsNone(manager._worker)
            legacy.assert_called_once()

            new_worker = Mock()
            new_worker.read.return_value = "wgc2"
            backend_value["val"] = "WGC（推荐）"
            with patch("whimbox.platform.windows.wgc.CaptureWorker", return_value=new_worker):
                self.assertEqual(manager.capture_window(1, 10), "wgc2")
            self.assertIs(manager._worker, new_worker)

    def test_frame_arrived_keeps_only_latest_frame_without_stalling_pool(self):
        import threading
        from types import SimpleNamespace

        class FakeFrame:
            def __init__(self, tag):
                self.tag = tag
                self.content_size = SimpleNamespace(width=320, height=180)
                self.closed = False

            def close(self):
                self.closed = True

        class BoundedPool:
            def __init__(self, capacity=2):
                self.capacity = capacity
                self.queue = []
                self.frames = []

            def push(self, tag, session):
                if len(self.queue) >= self.capacity:
                    return False  # Simulates WGC dropping new frames when pool is full.
                frame = FakeFrame(tag)
                self.frames.append(frame)
                self.queue.append(frame)
                session._on_frame_arrived(self, None)
                return True

            def try_get_next_frame(self):
                return self.queue.pop(0) if self.queue else None

        session = object.__new__(WindowSession)
        session.hwnd = 1
        session.size = (320, 180)
        session.pool = BoundedPool(capacity=2)
        session._frame_lock = threading.Lock()
        session._frame_ready = threading.Event()
        session._closed = False
        session._latest_frame = None

        # Push 5 frames while caller is sleeping: pool never fills and only the newest frame survives.
        for tag in ("f1", "f2", "f3", "f4", "f5"):
            self.assertTrue(session.pool.push(tag, session))

        self.assertTrue(all(frame.closed for frame in session.pool.frames[:-1]))
        self.assertFalse(session.pool.frames[-1].closed)

        fake_loop = SimpleNamespace(run_until_complete=lambda value: value)
        with patch("whimbox.platform.windows.wgc._client_slice", return_value=(slice(0, 180), slice(0, 320))), \
             patch.object(session, "_pixels", new=lambda frame, _ys, _xs: frame.tag):
            self.assertEqual(session.read(fake_loop), "f5")
        self.assertTrue(session.pool.frames[-1].closed)

    @unittest.skipUnless(os.getenv("WHIMBOX_WGC_SMOKE") == "1", "requires interactive Windows desktop")
    def test_real_window(self):
        import ctypes
        import win32api
        import win32con
        import win32gui
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "WhimboxWgcSmoke"
        current_brush = [win32gui.CreateSolidBrush(win32api.RGB(20, 100, 250))]
        brushes = list(current_brush)
        self.addCleanup(lambda: [win32gui.DeleteObject(b) for b in brushes])

        def set_color(r, g, b):
            brush = win32gui.CreateSolidBrush(win32api.RGB(r, g, b))
            brushes.append(brush)
            current_brush[0] = brush

        def paint(hwnd, msg, wp, lp):
            if msg == win32con.WM_PAINT:
                dc, ps = win32gui.BeginPaint(hwnd)
                try:
                    win32gui.FillRect(dc, win32gui.GetClientRect(hwnd), current_brush[0])
                finally:
                    win32gui.EndPaint(hwnd, ps)
                return 0
            if msg == win32con.WM_PRINTCLIENT:
                win32gui.FillRect(wp, win32gui.GetClientRect(hwnd), current_brush[0])
                return 0
            return win32gui.DefWindowProc(hwnd, msg, wp, lp)
        wc.lpfnWndProc = paint
        win32gui.RegisterClass(wc)
        self.addCleanup(win32gui.UnregisterClass, wc.lpszClassName, wc.hInstance)
        style = win32con.WS_OVERLAPPEDWINDOW
        hwnd = win32gui.CreateWindowEx(win32con.WS_EX_NOACTIVATE, wc.lpszClassName,
                                       "Whimbox WGC test", style, 70, 70, 400, 280,
                                       0, 0, wc.hInstance, None)
        self.addCleanup(win32gui.DestroyWindow, hwnd)
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
        worker = CaptureWorker()
        self.addCleanup(worker.close)
        for size in ((320, 180), (480, 300)):
            x, y, r, b = win32gui.GetWindowRect(hwnd)
            _, _, cw, ch = win32gui.GetClientRect(hwnd)
            win32gui.SetWindowPos(hwnd, 0, 70, 70, size[0]+r-x-cw, size[1]+b-y-ch,
                                  win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER)
            win32gui.InvalidateRect(hwnd, None, True)
            win32gui.UpdateWindow(hwnd)
            deadline = time.monotonic() + 3
            while True:
                win32gui.PumpWaitingMessages()
                try:
                    frame = worker.read((hwnd, os.getpid()))
                    if frame.shape == (size[1], size[0], 4) and all(
                        abs(int(pixel) - target) < 12
                        for y, x in [(12, 12), (-13, -13)]
                        for pixel, target in zip(frame[y, x, :3], (250, 100, 20))
                    ):
                        break
                except (ValueError, TimeoutError):
                    pass
                self.assertLess(time.monotonic(), deadline, "WGC client pixels or dimensions wrong")
                time.sleep(0.02)

        # Repaint several times without calling read() (simulating sleep between checks).
        # The very first read() must see the final color, not stale earlier frames.
        for rgb in ((220, 40, 40), (40, 220, 40), (240, 220, 40), (180, 40, 220)):
            set_color(*rgb)
            win32gui.InvalidateRect(hwnd, None, True)
            win32gui.UpdateWindow(hwnd)
            win32gui.PumpWaitingMessages()
            time.sleep(0.08)
        time.sleep(0.15)
        win32gui.PumpWaitingMessages()
        frame = worker.read((hwnd, os.getpid()))
        for y, x in [(12, 12), (-13, -13)]:
            for pixel, target in zip(frame[y, x, :3], (220, 40, 180)):
                self.assertLess(abs(int(pixel) - target), 12, f"got stale WGC frame pixel {frame[y, x, :3]}")
