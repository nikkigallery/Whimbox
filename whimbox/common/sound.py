"""Completion sound helper.

Uses the Windows Multimedia ``mciSendStringW`` API so no third-party audio
library is needed and the embedded Python stays lean.  The packaged clip is
``whimbox/assets/sounds/game_finish.mp3``.

Two details matter here and are easy to get wrong:

* **The MCI device alias is thread-bound.**  ``open`` and ``play`` must run on
  the same thread, otherwise ``play`` fails with 263 (invalid device name).
  Since callers sit on arbitrary worker threads, every playback owns its own
  short-lived thread.
* **The device must be closed when playback ends.**  ``type mpegvideo`` goes
  through DirectShow; the graph keeps its filters loaded until ``close``.  With
  LAV Filters installed (very common), that means a stray LAV icon in the
  notification area that only disappears when the process exits.  The backend
  is long-lived, so ``close`` is mandatory rather than cosmetic.
"""
from __future__ import annotations

import ctypes
import itertools
import os
import threading
import time
from pathlib import Path

from whimbox.common.logger import logger

# __file__ = <root>/whimbox/common/sound.py ; parents[1] = <root>/whimbox
SOUND_PATH = Path(__file__).resolve().parents[1] / "assets" / "sounds" / "game_finish.mp3"

_ALIAS_SEQ = itertools.count(1)
_POLL_SEC = 0.08
_START_TIMEOUT_SEC = 1.5
_MAX_PLAY_SEC = 120.0


def _mci():
    mci = ctypes.windll.winmm.mciSendStringW
    mci.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint,
        ctypes.c_void_p,
    ]
    mci.restype = ctypes.c_uint
    return mci


def _play_blocking(mci, alias: str) -> None:
    """Open, play and release the MCI device — all on the calling thread."""
    opened = False
    try:
        result = mci(f'open "{SOUND_PATH}" type mpegvideo alias {alias}', None, 0, None)
        if result != 0:
            logger.debug(f"cannot open completion sound (mci={result})")
            return
        opened = True
        if mci(f"play {alias}", None, 0, None) != 0:
            logger.debug("cannot start completion sound")
            return

        buf = ctypes.create_unicode_buffer(32)
        started = False
        t0 = time.monotonic()
        while time.monotonic() - t0 < _MAX_PLAY_SEC:
            buf.value = ""
            if mci(f"status {alias} mode", buf, 32, None) != 0:
                break
            mode = buf.value.strip().lower()
            if mode == "playing":
                started = True
            elif started:
                break                       # finished normally
            elif time.monotonic() - t0 > _START_TIMEOUT_SEC:
                break                       # never entered "playing"; don't wait
            time.sleep(_POLL_SEC)
    except Exception as exc:  # pragma: no cover - platform/audio device guard
        logger.debug(f"completion sound unavailable: {exc}")
    finally:
        if opened:
            # Releasing the graph is what unloads the DirectShow filters
            # (LAVAudio.ax etc.) and clears the tray icon they own.
            mci(f"stop {alias}", None, 0, None)
            mci(f"close {alias}", None, 0, None)


def play_game_finish_sound() -> bool:
    """Play the completion chime without blocking the caller.

    Returns True when playback was scheduled, False when the clip is missing or
    the multimedia API is unavailable.  Audio problems never raise.
    """
    if not SOUND_PATH.is_file():
        logger.debug(f"completion sound missing: {SOUND_PATH}")
        return False
    try:
        mci = _mci()
    except Exception as exc:  # pragma: no cover - non-Windows guard
        logger.debug(f"completion sound unavailable: {exc}")
        return False

    alias = f"whimbox_finish_{os.getpid()}_{next(_ALIAS_SEQ)}"
    threading.Thread(
        target=_play_blocking,
        args=(mci, alias),
        name="whimbox-sound",
        daemon=True,
    ).start()
    logger.debug(f"completion sound scheduled: {SOUND_PATH}")
    return True
