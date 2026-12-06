"""Completion sound helper.

Uses the Windows Multimedia ``mciSendStringW`` API so no third-party audio
library is needed and the embedded Python stays lean.  The packaged clip is
``whimbox/assets/sounds/game_finish.mp3``.
"""
from __future__ import annotations

import ctypes
from pathlib import Path

from whimbox.common.logger import logger

# __file__ = <root>/whimbox/common/sound.py ; parents[1] = <root>/whimbox
SOUND_PATH = Path(__file__).resolve().parents[1] / "assets" / "sounds" / "game_finish.mp3"
_ALIAS = "whimbox_game_finish"


def play_game_finish_sound() -> bool:
    """Play the completion chime. Never raises; returns True on success."""
    if not SOUND_PATH.is_file():
        logger.debug(f"completion sound missing: {SOUND_PATH}")
        return False
    try:
        winmm = ctypes.windll.winmm
        mci = winmm.mciSendStringW
        mci.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_void_p,
        ]
        mci.restype = ctypes.c_uint
        mci(f"close {_ALIAS}", None, 0, None)
        result = mci(
            f'open "{SOUND_PATH}" type mpegvideo alias {_ALIAS}',
            None,
            0,
            None,
        )
        if result != 0:
            logger.debug(f"cannot open completion sound (mci={result})")
            return False
        mci(f"play {_ALIAS}", None, 0, None)
        logger.debug(f"completion sound played: {SOUND_PATH}")
        return True
    except Exception as exc:  # pragma: no cover - platform/audio device guard
        logger.debug(f"completion sound unavailable: {exc}")
        return False
