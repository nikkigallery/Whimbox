"""实时截图预览测试工具。

用法示例:
    python -m whimbox.dev_tool.capture_preview
    python -m whimbox.dev_tool.capture_preview --interval 1.0
    python -m whimbox.dev_tool.capture_preview --backend printwindow

窗口快捷键:
    0 / 1 / 2 / 3 : 切换抓取间隔（连续 / 0.4s / 1.0s / 手动按空格）
    Space         : 立即抓取一帧
    d             : 开关 IconSkipDialog 匹配框与匹配率显示
    s             : 保存当前原始截图到 tools/snapshot/
    q / Esc       : 退出
"""

from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import time

import cv2
import numpy as np


WINDOW_NAME = "Whimbox Capture Preview"
INTERVAL_PRESETS = {
    ord("0"): ("continuous", 0.0),
    ord("1"): ("0.4s", 0.4),
    ord("2"): ("1.0s", 1.0),
    ord("3"): ("manual", None),
}


def _resolve_anchor_rect(posi, frame_shape):
    height = frame_shape[0]
    extra = height - 1080
    anchor = getattr(posi, "anchor", "")
    y_offset = 0
    if anchor in ("BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT"):
        y_offset = extra
    elif anchor in ("CENTER", "LEFT_CENTER", "RIGHT_CENTER"):
        y_offset = extra // 2
    return (int(posi.x1), int(posi.y1 + y_offset), int(posi.x2), int(posi.y2 + y_offset))


def _draw_hud(canvas: np.ndarray, lines: list[str]) -> None:
    line_height = 24
    padding = 10
    box_w = 560
    box_h = padding * 2 + line_height * len(lines)
    overlay = canvas.copy()
    cv2.rectangle(overlay, (10, 10), (10 + box_w, 10 + box_h), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.68, canvas, 0.32, 0, canvas)
    for index, text in enumerate(lines):
        y = 10 + padding + (index + 1) * line_height - 6
        cv2.putText(
            canvas,
            text,
            (20, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (235, 245, 255),
            1,
            cv2.LINE_AA,
        )


def _save_snapshot(frame: np.ndarray, snapshot_dir: Path) -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    out_path = snapshot_dir / f"capture_preview_{stamp}.png"
    cv2.imwrite(str(out_path), frame)
    return out_path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="预览 Whimbox 实际截图画面（支持 WGC / PrintWindow）")
    parser.add_argument(
        "--interval",
        type=float,
        default=0.0,
        help="两次截图间隔（秒），0 表示连续预览；例如 1.0 可模拟 skip_dialog 间隔",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=0.6,
        help="预览窗口缩放比例（默认 0.6）",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "printwindow"),
        default="auto",
        help="截图后端：auto（默认优先 WGC）或 printwindow",
    )
    parser.add_argument(
        "--no-skip-dialog",
        action="store_true",
        help="启动时关闭 IconSkipDialog 实时匹配叠加显示",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if args.backend == "printwindow":
        os.environ["WHIMBOX_CAPTURE_BACKEND"] = "printwindow"

    from whimbox.common.cvars import IMG_RATE
    from whimbox.common.path_lib import ROOT_PATH
    from whimbox.common.utils.img_utils import crop
    from whimbox.common.windows_dpi import enable_dpi_awareness
    from whimbox.interaction.interaction_core import itt
    from whimbox.ui.ui_assets import IconSkipDialog

    enable_dpi_awareness()

    scale = max(0.2, min(1.5, float(args.scale)))
    interval: float | None = max(0.0, float(args.interval))
    mode_label = "continuous" if interval == 0.0 else f"{interval:.2f}s"
    show_skip_dialog = not args.no_skip_dialog
    snapshot_dir = Path(ROOT_PATH).parent / "tools" / "snapshot"

    print(
        f"[{WINDOW_NAME}] 已启动 | backend={args.backend} | interval={mode_label}\n"
        "快捷键: 0=连续, 1=0.4s, 2=1.0s, 3=手动(Space抓帧), d=开关IconSkipDialog检测, s=保存截图, q/Esc=退出"
    )

    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
    window_sized = False
    last_frame: np.ndarray | None = None
    last_capture_at = 0.0
    last_cost_ms = 0.0
    capture_seq = 0
    fps_timestamps: list[float] = []
    skip_rate: float | None = None
    skip_hit = False
    status_hint = ""
    status_hint_until = 0.0
    force_next = True

    try:
        while True:
            now = time.monotonic()
            should_capture = force_next or (interval is not None and (now - last_capture_at >= interval))
            if should_capture:
                force_next = False
                t0 = time.perf_counter()
                frame = itt.capture()
                last_cost_ms = (time.perf_counter() - t0) * 1000.0
                last_capture_at = time.monotonic()
                capture_seq += 1
                fps_timestamps.append(last_capture_at)
                cutoff = last_capture_at - 1.0
                while fps_timestamps and fps_timestamps[0] < cutoff:
                    fps_timestamps.pop(0)

                if frame is not None and frame.size > 0:
                    last_frame = frame
                    if show_skip_dialog:
                        cropped = crop(frame, IconSkipDialog.cap_posi)
                        skip_rate = float(itt.get_img_existence(IconSkipDialog, ret_mode=IMG_RATE, cap=cropped))
                        skip_hit = skip_rate >= IconSkipDialog.threshold
                    else:
                        skip_rate = None
                        skip_hit = False

            if last_frame is not None:
                canvas = last_frame[:, :, :3].copy() if last_frame.shape[2] == 4 else last_frame.copy()
                if show_skip_dialog:
                    x1, y1, x2, y2 = _resolve_anchor_rect(IconSkipDialog.cap_posi, canvas.shape)
                    color = (60, 220, 80) if skip_hit else (150, 150, 150)
                    cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                    if skip_rate is not None:
                        tag = f"IconSkipDialog: {skip_rate:.3f} (thr={IconSkipDialog.threshold:.2f})"
                        cv2.putText(
                            canvas,
                            tag,
                            (max(10, x1 - 140), max(25, y1 - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.62,
                            color,
                            2,
                            cv2.LINE_AA,
                        )
            else:
                canvas = np.zeros((540, 960, 3), dtype=np.uint8)

            cap_mgr = getattr(itt.capture_obj, "_cap_mgr", None)
            backend = getattr(cap_mgr, "_backend", None) or "unknown"
            raw_res = getattr(itt.capture_obj, "resolution", None)
            raw_text = f"{raw_res[1]}x{raw_res[0]}" if raw_res else "N/A"
            norm_text = f"{last_frame.shape[1]}x{last_frame.shape[0]}" if last_frame is not None else "N/A"
            age_ms = (time.monotonic() - last_capture_at) * 1000.0 if last_capture_at else 0.0
            fps = len(fps_timestamps) if interval == 0.0 else (0.0 if not interval else 1.0 / interval)

            hud_lines = [
                f"Backend: {backend} | Raw: {raw_text} -> Norm: {norm_text}",
                f"Seq: #{capture_seq} | Cost: {last_cost_ms:.1f}ms | Age: {age_ms:.0f}ms | Mode: {mode_label} (~{fps:.1f}fps)",
                f"SkipDialog: {'HIT' if skip_hit else 'no'} ({skip_rate:.3f})" if (show_skip_dialog and skip_rate is not None) else "SkipDialog: off (press d)",
                "Keys: [0]Live [1]0.4s [2]1.0s [3]Manual [Space]Cap [d]Dialog [s]Save [q]Quit",
            ]
            if status_hint and time.monotonic() < status_hint_until:
                hud_lines.append(status_hint)

            _draw_hud(canvas, hud_lines)

            if not window_sized:
                cv2.resizeWindow(WINDOW_NAME, int(canvas.shape[1] * scale), int(canvas.shape[0] * scale))
                window_sized = True

            cv2.imshow(WINDOW_NAME, canvas)
            key = cv2.waitKey(15) & 0xFF

            if key in (ord("q"), 27):
                break
            if cv2.getWindowProperty(WINDOW_NAME, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key in INTERVAL_PRESETS:
                mode_label, interval = INTERVAL_PRESETS[key]
                force_next = True
            elif key == ord(" "):
                force_next = True
            elif key == ord("d"):
                show_skip_dialog = not show_skip_dialog
                force_next = True
            elif key == ord("s") and last_frame is not None:
                saved = _save_snapshot(last_frame, snapshot_dir)
                status_hint = f"Saved: {saved.name}"
                status_hint_until = time.monotonic() + 3.0
                print(f"[{WINDOW_NAME}] 已保存截图: {saved}")
    finally:
        cv2.destroyAllWindows()
        cap_mgr = getattr(itt.capture_obj, "_cap_mgr", None)
        if cap_mgr is not None and hasattr(cap_mgr, "close"):
            cap_mgr.close()


if __name__ == "__main__":
    main()
