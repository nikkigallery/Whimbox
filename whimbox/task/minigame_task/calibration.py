"""Round-time calibration for the background shuttle-adventure task.

A calibration run drives a handful of real mini-game rounds and writes the
normal ``shuttle_adventure_timeline.json`` log.  The average seconds per round
is then derived **from that log** (gaps between consecutive NEXT_ROUND marks)
and cached in ``logs/shuttle_adventure_calibration.json`` so later runs reuse
it instead of calibrating again.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from whimbox.common.logger import logger

# __file__ = <root>/whimbox/task/minigame_task/calibration.py
_ROOT = Path(__file__).resolve().parents[3]
LOG_DIR = _ROOT / "logs"
TIMELINE_PATH = LOG_DIR / "shuttle_adventure_timeline.json"
CALIBRATION_PATH = LOG_DIR / "shuttle_adventure_calibration.json"

DEFAULT_CALIBRATION_ROUNDS = 8
MIN_CALIBRATION_ROUNDS = 5
MAX_CALIBRATION_ROUNDS = 10
# N rounds produce N-1 consecutive gaps. 5 rounds -> 4 gaps.
MIN_GAP_SAMPLES = 4


def clamp_rounds(value: Any) -> int:
    """Clamp a requested calibration round count into the 5-10 window."""
    try:
        count = int(value)
    except (TypeError, ValueError):
        return DEFAULT_CALIBRATION_ROUNDS
    return max(MIN_CALIBRATION_ROUNDS, min(MAX_CALIBRATION_ROUNDS, count))


def analyze_timeline(
    path: str | Path = TIMELINE_PATH,
    exclude_gap_indices: set[int] | None = None,
) -> tuple[float | None, int]:
    """Read the produced timeline log and compute average seconds per round.

    Only gaps between consecutive ``NEXT_ROUND`` events are used: each gap
    covers one complete mini-game cycle (F search, transition, Optimal
    sequence, end transition), without the sampler-startup overhead that the
    first round carries.

    ``exclude_gap_indices`` is a zero-based index into the gap list (gap 0 is
    the interval between NEXT_ROUND #1 and #2). Use it to drop rounds that
    were interrupted or manually finished.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        logger.warning(f"cannot read shuttle timeline for calibration: {exc}")
        return None, 0

    marks: list[float] = []
    for entry in data.get("timeline", []):
        if not isinstance(entry, dict) or entry.get("event") != "NEXT_ROUND":
            continue
        mark = entry.get("t")
        if isinstance(mark, (int, float)) and not isinstance(mark, bool):
            marks.append(float(mark))

    excluded = exclude_gap_indices or set()
    gaps = [
        later - earlier
        for index, (earlier, later) in enumerate(zip(marks, marks[1:]))
        if later > earlier and index not in excluded
    ]
    if len(gaps) < MIN_GAP_SAMPLES:
        return None, len(gaps)
    return sum(gaps) / len(gaps), len(gaps)


def load_calibration(path: str | Path = CALIBRATION_PATH) -> dict[str, Any] | None:
    """Return the cached calibration, or None when it is absent/invalid."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        avg = float(data["avg_sec_per_round"])
        samples = int(data["samples"])
        if avg <= 0 or samples < MIN_GAP_SAMPLES:
            return None
        return data
    except Exception:
        return None


def save_calibration(
    avg: float,
    samples: int,
    rounds: int,
    delay_scale: float,
    path: str | Path = CALIBRATION_PATH,
    excluded_gap_indices: set[int] | None = None,
) -> dict[str, Any]:
    """Persist the measured average so all later runs can reuse it."""
    data = {
        "avg_sec_per_round": round(float(avg), 3),
        "samples": int(samples),
        "rounds": int(rounds),
        "delay_scale": round(float(delay_scale), 3),
        "calibrated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "timeline_source": str(TIMELINE_PATH),
        "excluded_gap_indices": sorted(excluded_gap_indices or []),
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    logger.info(
        f"shuttle calibration saved: {data['avg_sec_per_round']}s/round "
        f"({samples} gaps, scale={data['delay_scale']})"
    )
    return data
