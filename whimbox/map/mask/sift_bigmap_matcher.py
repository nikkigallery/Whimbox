"""Continuous-zoom big-map matching using SIFT + FLANN + 6-tile terrain verification."""
from __future__ import annotations

import math
import time
from itertools import combinations
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from whimbox.map.detection.cvars import BIGMAP_POSITION_SCALE_DICT
from whimbox.map.detection.map_assets import MAP_ASSETS_DICT

from .pearpal_debug import default_cache_dir


MIN_KNOWN_COVERAGE = 0.6


class _MatchError(RuntimeError):
    """Internal matching failure for insufficient map overlap or no valid peaks."""


def default_sift_cache_dir() -> Path:
    return Path(default_cache_dir()).parent / "sift"


def luma(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 2:
        return frame
    if frame.ndim == 3 and frame.shape[2] == 4:
        bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        return cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV)[:, :, 0]
    if frame.ndim == 3 and frame.shape[2] == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2YUV)[:, :, 0]
    raise ValueError(f"unsupported frame shape for luma: {frame.shape!r}")


def known_pixels(image: np.ndarray) -> np.ndarray:
    """Exclude missing tiles (zero pixels) and their eroded boundary."""
    return cv2.erode(
        (image > 0).astype(np.uint8),
        np.ones((7, 7), np.uint8),
    ).astype(np.float32)


def correlation_rates(
    image: np.ndarray,
    patch: np.ndarray,
    mask: np.ndarray | None = None,
    *,
    edges: bool = False,
) -> np.ndarray:
    if image.shape[0] < patch.shape[0] or image.shape[1] < patch.shape[1]:
        raise _MatchError("map matching region too small")
    if not edges and not np.any(image == 0):
        rates = cv2.matchTemplate(image, patch, cv2.TM_CCOEFF_NORMED, mask=mask)
        return np.nan_to_num(rates, nan=-1, posinf=-1, neginf=-1)
    valid = known_pixels(image)
    source, target = image.astype(np.float32), patch.astype(np.float32)
    if edges:
        source = cv2.GaussianBlur(source, (0, 0), 1) - cv2.GaussianBlur(source, (0, 0), 2)
        target = cv2.GaussianBlur(target, (0, 0), 1) - cv2.GaussianBlur(target, (0, 0), 2)
    else:
        source, target = source - 128.0, target - 128.0
    source *= valid
    weights = (
        np.ones(patch.shape, np.float32)
        if mask is None
        else (mask > 0).astype(np.float32)
    )

    def correlate(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return cv2.matchTemplate(a, b, cv2.TM_CCORR)

    count = correlate(valid, weights)
    size = np.maximum(count, 1.0)
    source_sum = correlate(source, weights)
    target_sum = correlate(valid, target * weights)
    source_var = np.maximum(correlate(source * source, weights) - source_sum ** 2 / size, 0.0)
    target_var = np.maximum(
        correlate(valid, target * target * weights) - target_sum ** 2 / size,
        0.0,
    )
    covariance = correlate(source, target * weights) - source_sum * target_sum / size
    denominator = np.sqrt(source_var * target_var)
    rates = covariance / np.maximum(denominator, 1.0)
    usable = (count >= weights.sum() * MIN_KNOWN_COVERAGE) & (denominator > 1.0)
    return np.nan_to_num(
        np.where(usable, np.clip(rates, -1.0, 1.0), -1.0),
        nan=-1.0,
        posinf=-1.0,
        neginf=-1.0,
    ).astype(np.float32)


def match_map(
    image: np.ndarray,
    patch: np.ndarray,
    mask: np.ndarray | None = None,
    peak_mask: np.ndarray | None = None,
    kernel: int = 5,
    minimum_score: float | None = None,
    *,
    edges: bool = False,
    anchor: tuple[float, float] | None = None,
) -> tuple[float, float, float, float]:
    rates = correlation_rates(image, patch, mask, edges=edges)
    valid = (rates > -1.0).astype(np.float32)
    weights = cv2.GaussianBlur(valid, (kernel, kernel), 0)
    baseline = cv2.GaussianBlur(rates * valid, (kernel, kernel), 0) / np.maximum(weights, 1e-6)
    local = np.where(valid > 0, rates - baseline, -np.inf)
    if peak_mask is not None:
        h, w = local.shape
        mh, mw = peak_mask.shape
        dh, dw = max(0, h - mh), max(0, w - mw)
        if dh or dw:
            peak_mask = cv2.copyMakeBorder(
                peak_mask,
                dh // 2,
                dh - dh // 2,
                dw // 2,
                dw - dw // 2,
                cv2.BORDER_CONSTANT,
                value=0,
            )
        oy, ox = (peak_mask.shape[0] - h) // 2, (peak_mask.shape[1] - w) // 2
        local = np.where(peak_mask[oy:oy + h, ox:ox + w] > 0, local, -np.inf)
    if minimum_score is not None:
        eligible = np.isfinite(local)
        strongest = float(np.max(rates[eligible])) if np.any(eligible) else -1.0
        credible = eligible & (rates >= max(minimum_score, strongest - 0.12))
        peaks = credible & (
            rates
            >= cv2.dilate(
                np.where(eligible, rates, -np.inf),
                np.ones((3, 3), np.uint8),
            )
        )
        interior = np.zeros_like(peaks)
        interior[1:-1, 1:-1] = True
        if np.any(peaks & interior):
            local = np.where(peaks & interior, local, -np.inf)
        elif np.any(peaks):
            local = np.where(peaks, local, -np.inf)
        elif np.any(credible):
            local = np.where(credible, local, -np.inf)
    _, detail, _, (px, py) = cv2.minMaxLoc(local)
    left, top = max(0, px - 4), max(0, py - 4)
    fine = rates[top:min(rates.shape[0], py + 4), left:min(rates.shape[1], px + 4)]
    if not fine.size or not np.isfinite(detail):
        raise _MatchError("no identifiable map region")
    _, score, _, (fx, fy) = cv2.minMaxLoc(
        cv2.resize(fine, None, fx=20, fy=20, interpolation=cv2.INTER_CUBIC)
    )
    if anchor is not None:
        return (
            left + (fx + 0.5) / 20.0 - 0.5 + anchor[0],
            top + (fy + 0.5) / 20.0 - 0.5 + anchor[1],
            float(score),
            float(detail),
        )
    return (
        left + fx / 20.0 - 1.0 + patch.shape[1] / 2.0,
        top + fy / 20.0 - 1.0 + patch.shape[0] / 2.0,
        float(score),
        float(detail),
    )


def _fit_scale_residual(
    tiles: list[dict[str, Any]],
    scale_05x: float,
    *,
    screen_center: tuple[float, float],
    scale_to_720: float,
) -> tuple[float, tuple[float, float]] | None:
    if len(tiles) < 3:
        return None
    pivots = np.float64([
        (t["roi"][0] + t["roi"][2] / 2.0, t["roi"][1] + t["roi"][3] / 2.0)
        for t in tiles
    ])
    centers = np.float64([(t["x"], t["y"]) for t in tiles])
    cx_screen, cy_screen = screen_center
    best_group: tuple[int, ...] = ()
    best_correction = 0.0
    best_proposal: tuple[float, float] | None = None
    tol = 2.5 * max(1.0, scale_05x * scale_to_720)
    for indices in combinations(range(len(tiles)), min(len(tiles), 3)):
        sub_p = pivots[list(indices)]
        sub_c = centers[list(indices)]
        pos = sub_p - sub_p.mean(axis=0)
        denom = float(np.sum(pos ** 2))
        if denom < 1.0:
            continue
        corr = float(np.sum(pos * (sub_c - sub_c.mean(axis=0))) / denom)
        if not (0.0002 < abs(corr) <= scale_05x * 0.14):
            continue
        adjusted = centers - (pivots - (cx_screen, cy_screen)) * corr
        proposal = np.median(adjusted[list(indices)], axis=0)
        inliers = [
            i
            for i in range(len(tiles))
            if math.hypot(adjusted[i, 0] - proposal[0], adjusted[i, 1] - proposal[1]) <= tol
        ]
        if len(inliers) > len(best_group):
            in_p = pivots[inliers]
            in_c = centers[inliers]
            in_pos = in_p - in_p.mean(axis=0)
            in_corr = float(
                np.sum(in_pos * (in_c - in_c.mean(axis=0)))
                / max(1.0, float(np.sum(in_pos ** 2)))
            )
            if 0.0002 < abs(in_corr) <= scale_05x * 0.14:
                best_group = tuple(inliers)
                best_correction = in_corr
                mean_adjusted = in_c.mean(axis=0) - (in_p.mean(axis=0) - (cx_screen, cy_screen)) * in_corr
                best_proposal = (float(mean_adjusted[0]), float(mean_adjusted[1]))
    if len(best_group) >= 3 and best_proposal is not None:
        return scale_05x + best_correction, best_proposal
    return None


def _terrain_pose(
    map_05x: np.ndarray,
    map_0125x: np.ndarray | None,
    gray: np.ndarray,
    hint_05x: tuple[float, float],
    *,
    scale_05x: float,
    radius: int = 16,
    allow_scale_fit: bool = True,
) -> tuple[tuple[float, float] | None, dict[str, Any]]:
    frame_h, frame_w = gray.shape[:2]
    screen_center = (frame_w / 2.0, frame_h / 2.0)
    scale_to_720 = frame_w / 1280.0
    scale_equiv = scale_05x * scale_to_720

    x, y = hint_05x
    ref_step = 4.0 if (scale_equiv >= 2.0 and map_0125x is not None) else 1.0
    ref_image = map_0125x if ref_step == 4.0 else map_05x
    ref_h, ref_w = ref_image.shape[:2]
    eff_scale = scale_05x / ref_step
    eff_radius = max(radius, round(16 * max(1.0, scale_equiv)))
    r_ref = max(12, round(eff_radius / ref_step))
    min_score = 0.55 if scale_equiv >= 1.4 else 0.60

    candidates: list[tuple[float, float]] = []
    candidate_scores: list[float] = []
    tiles: list[dict[str, Any]] = []
    sigma = 0.5 * math.sqrt(max(0.0, 1.0 / (eff_scale ** 2) - 1.0))
    filtered = cv2.GaussianBlur(gray, (0, 0), sigma) if sigma else gray

    tile_w = max(32, round(frame_w * (240.0 / 1280.0)))
    tile_h = max(32, round(frame_h * (200.0 / 720.0)))
    tops = (
        max(0, min(frame_h - tile_h, round(frame_h * (160.0 / 720.0)))),
        max(0, min(frame_h - tile_h, round(frame_h * (400.0 / 720.0)))),
    )
    lefts = (
        max(0, min(frame_w - tile_w, round(frame_w * (260.0 / 1280.0)))),
        max(0, min(frame_w - tile_w, round(frame_w * (500.0 / 1280.0)))),
        max(0, min(frame_w - tile_w, round(frame_w * (740.0 / 1280.0)))),
    )

    for top in tops:
        for left in lefts:
            sh = max(16, round(tile_h * eff_scale))
            sw = max(16, round(tile_w * eff_scale))
            yy, xx = np.indices((sh, sw), dtype=np.float32)
            sample = cv2.remap(
                filtered,
                left + (xx + 0.5) / eff_scale - 0.5,
                top + (yy + 0.5) / eff_scale - 0.5,
                cv2.INTER_LINEAR,
            )
            anchor = (
                (screen_center[0] - left) * eff_scale - 0.5,
                (screen_center[1] - top) * eff_scale - 0.5,
            )
            cx = x / ref_step - anchor[0]
            cy = y / ref_step - anchor[1]
            x0 = max(0, math.floor(cx - r_ref))
            y0 = max(0, math.floor(cy - r_ref))
            x1 = min(ref_w, math.ceil(cx + sample.shape[1] + r_ref))
            y1 = min(ref_h, math.ceil(cy + sample.shape[0] + r_ref))
            try:
                mx, my, rate, detail = match_map(
                    ref_image[y0:y1, x0:x1],
                    sample,
                    minimum_score=min_score,
                    anchor=anchor,
                )
            except (_MatchError, cv2.error):
                continue
            center = ((mx + x0) * ref_step, (my + y0) * ref_step)
            accepted = (
                all(math.isfinite(v) for v in (*center, rate, detail))
                and rate >= min_score
                and detail >= 0.01
                and math.hypot(center[0] - x, center[1] - y) <= eff_radius - 3 * ref_step
            )
            tiles.append({
                "roi": [left, top, tile_w, tile_h],
                "x": round(center[0], 2),
                "y": round(center[1], 2),
                "score": round(rate, 3),
                "peak": round(detail, 3),
                "accepted": accepted,
            })
            if accepted:
                candidates.append(center)
                candidate_scores.append(float(rate))

    tol = 2.2 * max(1.0, scale_equiv)
    group = next(
        (
            grp
            for size in range(len(candidates), 1, -1)
            for grp in combinations(range(len(candidates)), size)
            if all(
                math.dist(candidates[a], candidates[b]) <= tol
                for a, b in combinations(grp, 2)
            )
        ),
        (),
    )
    if allow_scale_fit and len(candidates) >= 3 and len(group) < max(3, len(candidates)):
        fitted = _fit_scale_residual(
            [t for t in tiles if t["accepted"]],
            scale_05x,
            screen_center=screen_center,
            scale_to_720=scale_to_720,
        )
        if fitted is not None:
            refined_scale, proposal = fitted
            fixed, details = _terrain_pose(
                map_05x,
                map_0125x,
                gray,
                proposal,
                scale_05x=refined_scale,
                radius=max(16, round(18 * max(1.0, refined_scale * scale_to_720))),
                allow_scale_fit=False,
            )
            if fixed is not None and details.get("agreed", 0) >= max(len(group), 3):
                return fixed, details

    agreed = bool(group)
    confidence = (
        float(np.median([candidate_scores[i] for i in group]))
        if agreed
        else 0.0
    )
    diagnostic: dict[str, Any] = {
        "tiles": tiles,
        "agreed": len(group),
        "accepted": agreed,
        "radius": eff_radius,
        "scale_05x": scale_05x,
        "confidence": confidence,
    }
    if not agreed:
        return None, diagnostic
    agreed_points = [candidates[i] for i in group]
    center_05x = tuple(float(value) for value in np.median(agreed_points, axis=0))
    diagnostic.update(x=round(center_05x[0], 2), y=round(center_05x[1], 2))
    return (center_05x[0], center_05x[1]), diagnostic


class SiftBigMapMatcher:
    """Track calibrated scale across continuous zoom and reacquire on zoom jumps."""

    def __init__(
        self,
        map_name: str,
        *,
        map_05x: np.ndarray | None = None,
        map_0125x: np.ndarray | None = None,
        source_path: Path | None = None,
        baseline_scale_1x: float | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self.map_name = map_name
        assets = MAP_ASSETS_DICT.get(map_name)
        if map_05x is None:
            if assets is None or "luma_05x" not in assets:
                raise RuntimeError(f"bigmap asset unavailable for {map_name!r}")
            self.map_05x = assets["luma_05x"].img
            self.source_path = (
                Path(assets["luma_05x"].path)
                if source_path is None and getattr(assets["luma_05x"], "path", None)
                else source_path
            )
        else:
            self.map_05x = map_05x
            self.source_path = source_path

        if map_0125x is not None:
            self.map_0125x: np.ndarray | None = map_0125x
        elif assets is not None and "luma_0125x" in assets:
            self.map_0125x = assets["luma_0125x"].img
        else:
            self.map_0125x = None

        resolved_baseline = (
            BIGMAP_POSITION_SCALE_DICT.get(map_name)
            if baseline_scale_1x is None
            else float(baseline_scale_1x)
        )
        if resolved_baseline is None or not math.isfinite(resolved_baseline) or resolved_baseline <= 0:
            raise RuntimeError(f"bigmap baseline scale unavailable for {map_name!r}")
        self.baseline_scale_1x = float(resolved_baseline)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_sift_cache_dir()

        self.detector = cv2.SIFT_create(
            nfeatures=28000,
            contrastThreshold=0.014,
            edgeThreshold=15,
        )
        self.ref_step = 2 if max(self.map_05x.shape[:2]) <= 4096 else 4
        self.scale_05x: float | None = None
        self.next_acquire = 0.0
        self.layers: list[tuple[str, np.ndarray, cv2.FlannBasedMatcher]] | None = None
        self._index_sec = 0.0

    def reset_state(self) -> None:
        self.scale_05x = None
        self.next_acquire = 0.0

    def consume_index_time(self) -> float:
        sec, self._index_sec = self._index_sec, 0.0
        return sec

    def locate(
        self,
        frame: np.ndarray,
        *,
        hint_1x: tuple[float, float] | None = None,
    ) -> tuple[tuple[float, float] | None, float | None, dict[str, Any]]:
        gray = luma(frame)
        hint_05x = (
            (float(hint_1x[0]) * 0.5, float(hint_1x[1]) * 0.5)
            if hint_1x is not None
            else None
        )
        diagnostic: dict[str, Any] = {}
        if self.scale_05x is not None and hint_05x is not None:
            center_05x, diagnostic = _terrain_pose(
                self.map_05x,
                self.map_0125x,
                gray,
                hint_05x,
                scale_05x=self.scale_05x,
            )
            diagnostic["search"] = "terrain_local"
            if center_05x is not None:
                self.scale_05x = float(diagnostic.get("scale_05x", self.scale_05x))
                scale_1x = self.scale_05x * 2.0
                diagnostic["scale"] = scale_1x
                return (center_05x[0] * 2.0, center_05x[1] * 2.0), scale_1x, diagnostic

            center_05x, diagnostic = _terrain_pose(
                self.map_05x,
                self.map_0125x,
                gray,
                hint_05x,
                scale_05x=self.scale_05x,
                radius=160,
            )
            diagnostic["search"] = "terrain_recovery"
            if center_05x is not None:
                self.scale_05x = float(diagnostic.get("scale_05x", self.scale_05x))
                scale_1x = self.scale_05x * 2.0
                diagnostic["scale"] = scale_1x
                return (center_05x[0] * 2.0, center_05x[1] * 2.0), scale_1x, diagnostic

        now = time.monotonic()
        if self.scale_05x is None and now < self.next_acquire:
            diagnostic.update(search="zoom_wait", accepted=False)
            return None, None, diagnostic

        center_05x, candidate = self._acquire(gray, hint_05x=hint_05x)
        if center_05x is not None:
            self.scale_05x = float(candidate["scale_05x"])
            self.next_acquire = 0.0
            scale_1x = self.scale_05x * 2.0
            candidate["scale"] = scale_1x
            return (center_05x[0] * 2.0, center_05x[1] * 2.0), scale_1x, candidate

        self.next_acquire = now + 0.25
        return None, None, {**candidate, "previous_scale_1x": (self.scale_05x * 2.0 if self.scale_05x else None)}

    def _ensure_index(self) -> bool:
        if self.layers is not None:
            return bool(self.layers)
        t0 = time.monotonic()
        step = self.ref_step
        cache_path = self.cache_dir / f"sift_{self.map_name}_s{step}_v2.npz"
        raw_layers: list[tuple[str, np.ndarray, np.ndarray]] = []
        source_mtime = (
            self.source_path.stat().st_mtime
            if self.source_path is not None and self.source_path.is_file()
            else 0.0
        )
        try:
            if cache_path.is_file() and cache_path.stat().st_mtime >= source_mtime:
                with np.load(cache_path) as data:
                    for lname in ("detail", "coarse"):
                        if f"{lname}_pts" in data and f"{lname}_desc" in data:
                            raw_layers.append((lname, data[f"{lname}_pts"], data[f"{lname}_desc"]))
        except Exception:
            raw_layers = []

        if not raw_layers:
            ys, xs = np.nonzero(self.map_05x)
            if xs.size == 0 or ys.size == 0:
                self.layers = []
                return False
            x0, y0 = int(xs.min() // step), int(ys.min() // step)
            x1 = min(self.map_05x.shape[1] // step, int(xs.max() // step) + 2)
            y1 = min(self.map_05x.shape[0] // step, int(ys.max() // step) + 2)
            detail_crop = self.map_05x[y0 * step:y1 * step, x0 * step:x1 * step]
            detail_ref = cv2.resize(detail_crop, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
            sources: list[tuple[str, np.ndarray, int, int]] = [("detail", detail_ref, x0, y0)]
            if step == 4 and self.map_0125x is not None:
                cx1 = min(self.map_0125x.shape[1], x1)
                cy1 = min(self.map_0125x.shape[0], y1)
                if cx1 > x0 and cy1 > y0:
                    sources.append(("coarse", self.map_0125x[y0:cy1, x0:cx1], x0, y0))

            save_dict: dict[str, np.ndarray] = {}
            for lname, ref, ox, oy in sources:
                known = cv2.erode((ref > 0).astype(np.uint8) * 255, np.ones((9, 9), np.uint8))
                kp, desc = self.detector.detectAndCompute(ref, known)
                if desc is not None and len(kp) >= 12:
                    pts = np.float32([(k.pt[0] + ox, k.pt[1] + oy) for k in kp])
                    raw_layers.append((lname, pts, desc))
                    save_dict[f"{lname}_pts"] = pts
                    save_dict[f"{lname}_desc"] = desc
            if save_dict:
                try:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    np.savez(cache_path, **save_dict)
                except Exception:
                    pass

        built: list[tuple[str, np.ndarray, cv2.FlannBasedMatcher]] = []
        for lname, pts, desc in raw_layers:
            idx = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=64))
            idx.add([desc])
            idx.train()
            built.append((lname, pts, idx))
        self.layers = built
        self._index_sec = max(0.0, time.monotonic() - t0)
        return bool(self.layers)

    def _acquire(
        self,
        gray: np.ndarray,
        *,
        hint_05x: tuple[float, float] | None = None,
    ) -> tuple[tuple[float, float] | None, dict[str, Any]]:
        if not self._ensure_index():
            return None, {"search": "zoom_features", "accepted": False, "reason": "reference_features"}

        frame_h, frame_w = gray.shape[:2]
        screen_center = (frame_w / 2.0, frame_h / 2.0)
        scale_to_720 = frame_w / 1280.0
        baseline_05x = self.baseline_scale_1x * (1920.0 / frame_w) * 0.5
        best_diag: dict[str, Any] = {"search": "zoom_features", "accepted": False}

        ordered_layers = (
            list(reversed(self.layers))
            if (self.scale_05x is not None and (self.scale_05x * scale_to_720) >= 1.25)
            else self.layers
        )

        crop_y0 = max(0, round(frame_h * (80.0 / 720.0)))
        crop_y1 = min(frame_h, round(frame_h * (660.0 / 720.0)))
        crop_x0 = max(0, round(frame_w * (160.0 / 1280.0)))
        crop_x1 = min(frame_w, round(frame_w * (1120.0 / 1280.0)))
        roi_gray = gray[crop_y0:crop_y1, crop_x0:crop_x1]

        base_fx = 1280.0 / frame_w
        min_span_x = frame_w * (140.0 / 1280.0)
        min_span_y = frame_h * (100.0 / 720.0)

        for fx_rel in (0.25, 0.5):
            fx = fx_rel * base_fx
            sample = cv2.resize(roi_gray, None, fx=fx, fy=fx, interpolation=cv2.INTER_AREA)
            keypoints, descriptors = self.detector.detectAndCompute(sample, None)
            if descriptors is None or len(keypoints) < 8:
                continue
            q_pts = np.float32([(k.pt[0] / fx + crop_x0, k.pt[1] / fx + crop_y0) for k in keypoints])
            for lname, r_pts, idx in ordered_layers or ():
                neighbors = idx.knnMatch(descriptors, k=2)
                pairs = [
                    pair[0]
                    for pair in neighbors
                    if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance
                ]
                if len(pairs) > best_diag.get("feature_matches", 0):
                    best_diag["feature_matches"] = len(pairs)
                if len(pairs) < 8:
                    continue
                source = q_pts[[p.queryIdx for p in pairs]]
                target = r_pts[[p.trainIdx for p in pairs]]
                matrix, inliers = cv2.estimateAffinePartial2D(
                    source,
                    target,
                    method=cv2.RANSAC,
                    ransacReprojThreshold=3.2,
                    maxIters=2000,
                    confidence=0.995,
                )
                if matrix is None or inliers is None:
                    continue
                selected = inliers.ravel().astype(bool)
                count = int(selected.sum())
                scale_05x = float(math.hypot(matrix[0, 0], matrix[1, 0]) * self.ref_step)
                angle = math.degrees(math.atan2(matrix[1, 0], matrix[0, 0]))
                diagnostic: dict[str, Any] = {
                    "search": f"zoom_{lname}",
                    "accepted": False,
                    "feature_matches": len(pairs),
                    "feature_inliers": count,
                    "scale_05x": scale_05x,
                    "rotation": round(angle, 3),
                }
                best_diag = diagnostic
                if (
                    count < 8
                    or count < len(pairs) * 0.32
                    or abs(angle) > 1.5
                    or not (baseline_05x * 0.75 <= scale_05x <= baseline_05x * 12.0)
                ):
                    continue
                span = np.ptp(source[selected], axis=0)
                if span[0] < min_span_x or span[1] < min_span_y:
                    continue
                center_vec = (matrix @ np.array([screen_center[0], screen_center[1], 1.0])) * self.ref_step
                center_05x = (float(center_vec[0]), float(center_vec[1]))
                for mult in (1.0, 0.97, 1.03):
                    verified, terrain = _terrain_pose(
                        self.map_05x,
                        self.map_0125x,
                        gray,
                        center_05x,
                        scale_05x=scale_05x * mult,
                        radius=40,
                    )
                    if verified is not None:
                        final_scale_05x = float(terrain.get("scale_05x", scale_05x * mult))
                        diagnostic.update(terrain)
                        diagnostic["scale_05x"] = final_scale_05x
                        return verified, diagnostic

        if hint_05x is not None:
            center_05x, hint_diag = self._acquire_around_hint(gray, hint_05x)
            if center_05x is not None:
                return center_05x, hint_diag
        return None, best_diag

    def _acquire_around_hint(
        self,
        gray: np.ndarray,
        hint_05x: tuple[float, float],
    ) -> tuple[tuple[float, float] | None, dict[str, Any]]:
        frame_h, frame_w = gray.shape[:2]
        scale_to_720 = frame_w / 1280.0
        baseline_05x = self.baseline_scale_1x * (1920.0 / frame_w) * 0.5

        crop_y0 = max(0, round(frame_h * (140.0 / 720.0)))
        crop_y1 = min(frame_h, round(frame_h * (580.0 / 720.0)))
        crop_x0 = max(0, round(frame_w * (260.0 / 1280.0)))
        crop_x1 = min(frame_w, round(frame_w * (1020.0 / 1280.0)))
        crop = gray[crop_y0:crop_y1, crop_x0:crop_x1]

        hx, hy = hint_05x
        r_map = 700
        mx0, my0 = max(0, int(hx - r_map)), max(0, int(hy - r_map))
        mx1 = min(self.map_05x.shape[1], int(hx + r_map))
        my1 = min(self.map_05x.shape[0], int(hy + r_map))
        local_region = self.map_05x[my0:my1, mx0:mx1]
        local_detail = (
            cv2.resize(local_region, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
            if local_region.shape[0] >= 16 and local_region.shape[1] >= 16
            else None
        )
        bx, by = hx * 0.25, hy * 0.25
        source = self.map_0125x
        best: tuple[float, float, tuple[float, float]] | None = None

        for i in range(24):
            scale_05x = baseline_05x * (1.095 ** i)
            scale_equiv = scale_05x * scale_to_720
            patch = cv2.resize(
                crop,
                None,
                fx=scale_05x * 0.25,
                fy=scale_05x * 0.25,
                interpolation=cv2.INTER_AREA,
            )
            if patch.shape[0] < 24 or patch.shape[1] < 32:
                continue
            if (
                local_detail is not None
                and scale_equiv <= 1.5
                and patch.shape[0] + 10 < local_detail.shape[0]
                and patch.shape[1] + 10 < local_detail.shape[1]
            ):
                try:
                    mx, my, score, peak = match_map(
                        local_detail,
                        patch,
                        kernel=7,
                        minimum_score=0.42,
                    )
                    if all(math.isfinite(v) for v in (mx, my, score, peak)) and score >= 0.45:
                        if best is None or score > best[0]:
                            best = (score, scale_05x, (mx0 + mx * 4.0, my0 + my * 4.0))
                except (_MatchError, cv2.error):
                    pass
            if source is not None and scale_equiv >= 1.1:
                pad_x = max(120, patch.shape[1] // 2 + 64)
                pad_y = max(100, patch.shape[0] // 2 + 64)
                x0, y0 = max(0, round(bx - pad_x)), max(0, round(by - pad_y))
                x1 = min(source.shape[1], round(bx + pad_x))
                y1 = min(source.shape[0], round(by + pad_y))
                if y1 - y0 > patch.shape[0] + 8 and x1 - x0 > patch.shape[1] + 8:
                    try:
                        mx, my, score, peak = match_map(
                            source[y0:y1, x0:x1],
                            patch,
                            kernel=7,
                            minimum_score=0.45,
                        )
                        if all(math.isfinite(v) for v in (mx, my, score, peak)) and score >= 0.48:
                            if best is None or score > best[0]:
                                best = (score, scale_05x, ((mx + x0) * 4.0, (my + y0) * 4.0))
                    except (_MatchError, cv2.error):
                        pass

        if best is not None:
            _, scale_05x, candidate = best
            for mult in (1.0, 0.96, 1.04):
                center_05x, terrain = _terrain_pose(
                    self.map_05x,
                    self.map_0125x,
                    gray,
                    candidate,
                    scale_05x=scale_05x * mult,
                    radius=48,
                )
                if center_05x is not None:
                    terrain["search"] = "zoom_hint_pyramid"
                    return center_05x, terrain
        return None, {"search": "zoom_hint_pyramid", "accepted": False}
