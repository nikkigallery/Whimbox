"""Unit tests for the shuttle-adventure round-time calibration and ETA rule."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from whimbox.task.minigame_task.calibration import (
    analyze_timeline,
    clamp_rounds,
    load_calibration,
    save_calibration,
)
from whimbox.task.minigame_task import shuttle_adventure_task as mod


class CalibrationLogTests(unittest.TestCase):
    def test_average_is_read_from_timeline_log(self):
        # 5 NEXT_ROUND marks -> 4 gaps: 28, 28.5, 27.5, 28.5 -> avg 28.125
        marks = [0.0, 28.0, 56.5, 84.0, 112.5]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "timeline.json"
            payload = {
                "timeline": [
                    {"t": t, "event": "NEXT_ROUND", "round": i + 1}
                    for i, t in enumerate(marks)
                ]
                + [{"t": 120.0, "event": "STOP"}]
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            avg, samples = analyze_timeline(path)
            self.assertEqual(samples, 4)
            self.assertAlmostEqual(avg, 28.125, places=3)

    def test_excluded_gap_is_dropped_before_averaging(self):
        # Same shape as the 2026-12-01 run: gap index 2 was a manually
        # finished round (36.5s) and must not skew the average.
        marks = [0.0, 28.922, 56.141, 92.641, 121.266, 149.782, 177.485, 205.516]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "timeline.json"
            payload = {
                "timeline": [
                    {"t": t, "event": "NEXT_ROUND", "round": i + 1}
                    for i, t in enumerate(marks)
                ]
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            avg_raw, n_raw = analyze_timeline(path)
            avg_clean, n_clean = analyze_timeline(path, exclude_gap_indices={2})
            self.assertEqual(n_raw, 7)
            self.assertEqual(n_clean, 6)
            self.assertAlmostEqual(avg_clean, 28.169, places=2)
            self.assertGreater(avg_raw, avg_clean)

    def test_too_few_rounds_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "timeline.json"
            payload = {"timeline": [{"t": t, "event": "NEXT_ROUND"} for t in (0, 30, 60)]}
            path.write_text(json.dumps(payload), encoding="utf-8")
            avg, samples = analyze_timeline(path)
            self.assertIsNone(avg)
            self.assertEqual(samples, 2)

    def test_cache_roundtrip_and_clamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cal.json"
            self.assertIsNone(load_calibration(path))
            save_calibration(28.125, 4, 5, 1.0, path)
            cached = load_calibration(path)
            self.assertAlmostEqual(cached["avg_sec_per_round"], 28.125)
            self.assertEqual(cached["samples"], 4)
            self.assertEqual(cached["delay_scale"], 1.0)
        self.assertEqual(clamp_rounds(1), 5)
        self.assertEqual(clamp_rounds(99), 10)
        self.assertEqual(clamp_rounds("bad"), 8)


class EtaRuleTests(unittest.TestCase):
    def _make_task(self, calibration):
        with (
            patch.object(mod, "load_calibration", return_value=calibration),
            patch.object(mod, "WindowPixelProbe"),
            patch.object(mod.HANDLE_OBJ, "get_handle", return_value=123),
            patch.object(mod.HANDLE_OBJ, "pid", 456),
        ):
            return mod.ShuttleAdventureTask(
                session_id="test", max_rounds=100, delay_scale=1.0
            )

    def test_eta_is_measured_avg_times_total_minus_elapsed(self):
        task = self._make_task(
            {
                "avg_sec_per_round": 30.0,
                "samples": 7,
                "delay_scale": 1.0,
                "calibrated_at": "2026-12-01 16:00:00",
            }
        )
        # Simulate 100 seconds of elapsed wall time on a 100-round run.
        task._t0 = time.monotonic() - 100.0
        progress = task.get_progress()
        self.assertEqual(progress["eta_source"], "calibrated")
        self.assertAlmostEqual(progress["avg_sec_per_round"], 30.0)
        self.assertAlmostEqual(progress["eta_sec"], 30.0 * 100 - 100.0, delta=0.5)
        self.assertEqual(progress["sample_rounds"], 7)
        self.assertEqual(progress["calibrating"], False)

    def test_missing_cache_triggers_calibration_with_nominal_eta(self):
        task = self._make_task(None)
        task._t0 = time.monotonic() - 10.0
        progress = task.get_progress()
        self.assertTrue(progress["calibrating"])
        self.assertEqual(progress["calibration_target"], 8)
        self.assertEqual(progress["eta_source"], "calibrating")
        self.assertAlmostEqual(progress["avg_sec_per_round"], 28.2, places=1)

    def test_calibration_only_mode_caps_rounds(self):
        with (
            patch.object(mod, "load_calibration", return_value=None),
            patch.object(mod, "WindowPixelProbe"),
            patch.object(mod.HANDLE_OBJ, "get_handle", return_value=123),
            patch.object(mod.HANDLE_OBJ, "pid", 456),
        ):
            task = mod.ShuttleAdventureTask(
                session_id="test", calibration_only=True, calibration_rounds=9
            )
        self.assertEqual(task.max_rounds, 9)
        self.assertEqual(task._calibration_target, 9)
        self.assertTrue(task._calibrating)


if __name__ == "__main__":
    unittest.main()
