"""Detect the NPC's first-time mini-game dialogue and click "现在就开始游戏吧".

On the first visit the NPC shows three choices; pressing F (the default the
background loop sends) selects the highlighted first one, "我想了解一下规则",
which opens an unwanted rules panel.  Before the very first seek-F we OCR the
window and, if the "现在就开始游戏吧" choice is present, borrow the foreground
once and click it.  Simplified and Traditional Chinese are both accepted.
"""
from __future__ import annotations

from typing import Any

from whimbox.common.logger import logger

# In Simplified the option is 现在就开始游戏吧！; in Traditional it is
# 現在就開始遊戲吧！.  Match on the invariant core "就...开始/開始...游戏/遊戲".
_START_KEYS = ("開始遊戲", "开始游戏", "開始遊戲吧", "开始游戏吧")
_EXCLUDE_KEYS = ("規則", "规则", "不想玩", "暫時", "暂时")


def find_start_game_option(frame, ocr: Any | None = None):
    """Return ``(cx, cy, text)`` of the start-game option, or ``None``.

    ``frame`` is a BGR window frame (PrintWindow output); coordinates are
    window-relative and map 1:1 to the window rectangle. OCR is optional and
    injected by the caller so tests can fake it.
    """
    if ocr is None:
        from whimbox.api.ocr_rapid import ocr as _ocr

        ocr = _ocr
    if frame is None or getattr(frame, "size", 0) == 0:
        return None
    try:
        boxes = ocr.detect_and_ocr(frame)
    except Exception as exc:  # pragma: no cover - OCR engine guard
        logger.warning(f"dialogue OCR failed: {exc}")
        return None
    if not boxes:
        return None

    hits: list[tuple[int, int, str]] = []
    for text, box in boxes.items():
        if not text or any(ex in text for ex in _EXCLUDE_KEYS):
            continue
        if not any(key in text for key in _START_KEYS):
            continue
        # box = [x1, y1, x2, y2] of the OCR text line; click its centre.
        try:
            cx = (float(box[0]) + float(box[2])) / 2
            cy = (float(box[1]) + float(box[3])) / 2
        except (TypeError, IndexError, ValueError):
            continue
        hits.append((int(cx), int(cy), text))

    if not hits:
        return None
    hit = hits[0]
    logger.debug(f"start-game dialogue option found: {hit}")
    return hit
