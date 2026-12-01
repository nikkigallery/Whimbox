"""Window-level pixel sampling that keeps working under full occlusion.

Measured on Infinity Nikki (UE5):

* ``GetWindowDC`` / ``GetDC`` + ``GetPixel`` return a constant window
  background color and carry no game information.
* DXGI / D3D frame grabs return black or white.
* ``PrintWindow`` + DIB returns real game pixels even when another window
  completely covers the game, at roughly 35-40 ms per whole-window grab.

This module is the production form of ``tests/test_pw_color_probe.py``.
It uses the exact same geometry as the 按键精灵 PowerShell helper: whole
window rectangle (including title bar), PrintWindow flag 2, top-down DIB.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32

_user32.SetProcessDPIAware()


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user32.PrintWindow.restype = wintypes.BOOL
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC,
    ctypes.POINTER(BITMAPINFO),
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE,
    wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ


class WindowPixelProbe:
    """Sample one pixel of a window using PrintWindow + DIB.

    The probe allocates its DIB once and reuses it, so a sample costs one
    PrintWindow call plus one array read. Call ``close()`` when done.
    """

    def __init__(self, hwnd: int):
        if not hwnd:
            raise ValueError("WindowPixelProbe requires a non-zero hwnd")
        self.hwnd = int(hwnd)
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect failed")
        self.width = rect.right - rect.left
        self.height = rect.bottom - rect.top
        if self.width < 50 or self.height < 50:
            raise RuntimeError(f"bad window size {self.width}x{self.height}")

        # Whole-window centre, same point the PowerShell helper samples.
        self.x = self.width // 2
        self.y = self.height // 2

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        self._mem_dc = _gdi32.CreateCompatibleDC(None)
        self._bits = ctypes.c_void_p()
        self._dib = _gdi32.CreateDIBSection(
            self._mem_dc, ctypes.byref(bmi), 0, ctypes.byref(self._bits), None, 0
        )
        if not self._dib or not self._bits.value:
            raise RuntimeError("CreateDIBSection failed")
        self._old = _gdi32.SelectObject(self._mem_dc, self._dib)
        self._pixels = ctypes.cast(self._bits, ctypes.POINTER(ctypes.c_uint32))
        self._closed = False

    def sample(self) -> tuple[int, int, int] | None:
        """Return the RGB at the window centre, or ``None`` if capture failed."""
        if self._closed:
            return None
        if not _user32.PrintWindow(self.hwnd, self._mem_dc, 2):
            return None
        if self.x < 0 or self.x >= self.width or self.y < 0 or self.y >= self.height:
            return None
        value = self._pixels[self.y * self.width + self.x]
        return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)

    def grab_frame(self):
        """Return a top-down BGR numpy frame of the whole window (for template matching).

        Uses the same PrintWindow+DIB buffer as ``sample()``; the DIB is BGRA
        in memory, so we drop alpha and keep BGR order for cv2.  Window
        coordinates map 1:1 to frame coordinates (origin = window top-left).
        """
        import numpy as np

        if self._closed:
            return None
        if not _user32.PrintWindow(self.hwnd, self._mem_dc, 2):
            return None
        arr = np.ctypeslib.as_array(
            ctypes.cast(self._bits, ctypes.POINTER(ctypes.c_uint8)),
            shape=(self.height, self.width, 4),
        )
        return arr[:, :, :3].copy()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            _gdi32.SelectObject(self._mem_dc, self._old)
            _gdi32.DeleteObject(self._dib)
            _gdi32.DeleteDC(self._mem_dc)
        except Exception:
            pass

    def __enter__(self) -> "WindowPixelProbe":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
