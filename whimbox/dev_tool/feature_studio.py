"""交互式 UI 特征制作工具：python -m whimbox.dev_tool.feature_studio --name IconExample。"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re

import cv2
import numpy as np


SUPPORTED_SHAPES = {(1080, 1920), (1200, 1920)}
WINDOW = "Feature Studio"
CONTROLS = "Thresholds"
TRACKBARS = (
    ("H min", 0, 179), ("H max", 179, 179),
    ("S min", 0, 255), ("S max", 255, 255),
    ("V min", 200, 255), ("V max", 255, 255),
    ("Gray lower", 210, 255), ("Gray upper", 255, 255),
)


def normalize_capture(image: np.ndarray) -> np.ndarray:
    if image is None or image.size == 0:
        raise ValueError("截图为空，请确认游戏窗口可用")
    if image.ndim != 3 or image.shape[2] not in (3, 4):
        raise ValueError("截图必须是 BGR 或 BGRA 图像")
    return image[:, :, :3].copy()


def validate_roi(roi: tuple[int, int, int, int] | None, shape: tuple[int, ...]) -> tuple[int, int, int, int]:
    if roi is None:
        raise ValueError("请先按 R 框选目标区域")
    x, y, w, h = roi
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > shape[1] or y + h > shape[0]:
        raise ValueError("框选区域超出截图范围")
    return roi


def threshold_mask(image: np.ndarray, mode: str, settings: dict[str, int]) -> np.ndarray:
    if mode == "raw":
        return np.full(image.shape[:2], 255, dtype=np.uint8)
    if mode == "hsv":
        lower = [settings["H min"], settings["S min"], settings["V min"]]
        upper = [settings["H max"], settings["S max"], settings["V max"]]
        if any(lo > hi for lo, hi in zip(lower, upper)):
            raise ValueError("HSV 下限不能高于上限")
        from whimbox.common.utils.img_utils import process_with_hsv_limit
        return process_with_hsv_limit(image, lower, upper)
    if mode == "gray":
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, settings["Gray lower"], settings["Gray upper"], cv2.THRESH_BINARY)
        return mask
    raise ValueError(f"未知模式：{mode}")


def build_feature(image: np.ndarray, roi: tuple[int, int, int, int] | None, mode: str,
                  settings: dict[str, int]) -> tuple[np.ndarray, np.ndarray]:
    """返回黑底原色特征图和阈值预览；与 ImgIcon 的阈值处理保持一致。"""
    x, y, w, h = validate_roi(roi, image.shape)
    mask = threshold_mask(image[y:y + h, x:x + w], mode, settings)
    if cv2.countNonZero(mask) == 0:
        raise ValueError("当前阈值没有选中任何像素")
    feature = np.zeros_like(image)
    feature[y:y + h, x:x + w] = cv2.bitwise_and(image[y:y + h, x:x + w],
                                               image[y:y + h, x:x + w], mask=mask)
    preview = np.zeros(image.shape[:2], dtype=np.uint8)
    preview[y:y + h, x:x + w] = mask
    return feature, preview


def validate_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("名称须以英文字母开头，且只包含英文字母、数字和下划线")
    return name


def save_png(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"文件已存在，不会覆盖：{path}")
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise OSError("PNG 编码失败")
    path.write_bytes(encoded.tobytes())


def match_saved_feature(path: Path, screenshot: np.ndarray, mode: str,
                        settings: dict[str, int]) -> float:
    """使用与 itt.get_img_existence 相同的 ImgIcon、裁剪及相似度逻辑。"""
    from whimbox.common.cvars import IMG_RATE
    from whimbox.common.utils.img_utils import crop, similar_img, process_with_hsv_limit
    from whimbox.ui.template.img_manager import ImgIcon

    options = {"hsv_limit": None, "gray_limit": None}
    if mode == "hsv":
        options["hsv_limit"] = (
            [settings["H min"], settings["S min"], settings["V min"]],
            [settings["H max"], settings["S max"], settings["V max"]],
        )
    elif mode == "gray":
        options["gray_limit"] = (settings["Gray lower"], settings["Gray upper"])
    icon = ImgIcon(path=str(path), name=path.stem, is_bbg=True, **options)
    search = crop(screenshot, icon.cap_posi)
    if mode == "hsv":
        search = process_with_hsv_limit(search, *options["hsv_limit"])
    elif mode == "gray":
        search = cv2.cvtColor(search, cv2.COLOR_BGR2GRAY)
        _, search = cv2.threshold(search, *options["gray_limit"], cv2.THRESH_BINARY)
    if search.shape[0] < icon.image.shape[0] or search.shape[1] < icon.image.shape[1]:
        raise ValueError("测试截图尺寸小于特征模板")
    return float(similar_img(search, icon.image, ret_mode=IMG_RATE))


def select_roi(image: np.ndarray) -> tuple[int, int, int, int] | None:
    scale = min(1.0, 1280 / image.shape[1], 720 / image.shape[0])
    preview = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image
    x, y, w, h = map(int, cv2.selectROI("Select target; Enter confirms", preview, showCrosshair=True))
    cv2.destroyWindow("Select target; Enter confirms")
    if not w or not h:
        return None
    x1, y1 = round(x / scale), round(y / scale)
    x2, y2 = min(image.shape[1], round((x + w) / scale)), min(image.shape[0], round((y + h) / scale))
    return x1, y1, x2 - x1, y2 - y1


def read_settings() -> dict[str, int]:
    return {name: cv2.getTrackbarPos(name, CONTROLS) for name, _, _ in TRACKBARS}


def print_config(name: str, mode: str, settings: dict[str, int]) -> None:
    args = ["threshold=0.90", "is_bbg=True"]
    if mode == "hsv":
        args.append(f'hsv_limit=([{settings["H min"]}, {settings["S min"]}, {settings["V min"]}], '
                    f'[{settings["H max"]}, {settings["S max"]}, {settings["V max"]}])')
    elif mode == "gray":
        args.append(f'gray_limit=({settings["Gray lower"]}, {settings["Gray upper"]})')
    args.append("anchor=ANCHOR_TOP_LEFT")
    print(f"在 ui_assets.py 中按需添加：{name} = ImgIcon({', '.join(args)})")


def main() -> None:
    parser = argparse.ArgumentParser(description="截图、阈值调试、制作黑底特征图及测试匹配度")
    parser.add_argument("--image", type=Path, help="从已有截图开始；不指定则按 C 截取游戏画面")
    parser.add_argument("--test-image", type=Path, help="测试匹配时使用已有截图，不指定则截取当前游戏画面")
    parser.add_argument("--name", help="保存时使用的特征名，例如 IconDailyRewardFeature1")
    parser.add_argument("--output-dir", type=Path, help="特征图输出目录")
    args = parser.parse_args()

    from whimbox.common.path_lib import ROOT_PATH
    output_dir = args.output_dir or Path(ROOT_PATH) / "assets" / "imgs" / "Windows" / "UI"
    snapshot_dir = Path(ROOT_PATH).parent / "tools" / "snapshot"
    image = None
    if args.image:
        raw = cv2.imdecode(np.fromfile(str(args.image), dtype=np.uint8), cv2.IMREAD_COLOR)
        image = normalize_capture(raw)
    roi = None
    mode = "raw"
    saved_path = None
    saved_mode = None
    saved_settings = None
    last_preview_error = None

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW, 1100, 650)
    cv2.namedWindow(CONTROLS, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(CONTROLS, 520, 320)
    for name, initial, maximum in TRACKBARS:
        cv2.createTrackbar(name, CONTROLS, initial, maximum, lambda _value: None)
    print("C 截图并自动存原图 | R 框选 | H HSV | G 灰度 | N 原色 | S 保存 | T 测试新截图 | Q 退出")
    print("选取 ROI 后调节阈值；预览中白色为保留像素。保存时黑底以外保留原色。")
    try:
        while cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) >= 1:
            settings = read_settings()
            if image is None:
                canvas = np.zeros((540, 960, 3), dtype=np.uint8)
                cv2.putText(canvas, "Press C to capture game", (50, 90),
                            cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
            else:
                canvas = image.copy()
                if roi is not None:
                    try:
                        _, mask = build_feature(image, roi, mode, settings)
                        canvas = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR) if mode != "raw" else canvas
                        last_preview_error = None
                    except ValueError as exc:
                        if str(exc) != last_preview_error:
                            print(f"阈值提示：{exc}")
                            last_preview_error = str(exc)
                    x, y, w, h = roi
                    cv2.rectangle(canvas, (x, y), (x + w, y + h), (0, 255, 0), 2)
            cv2.imshow(WINDOW, canvas)
            key = cv2.waitKey(50) & 0xFF
            if key in (ord("q"), 27):
                break
            try:
                if key == ord("c"):
                    from whimbox.interaction.interaction_core import itt
                    image = normalize_capture(itt.capture())
                    roi = None
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    shot_path = snapshot_dir / f"{stamp}.png"
                    save_png(shot_path, image)
                    print(f"原图已保存：{shot_path}，尺寸 {image.shape[1]}x{image.shape[0]}")
                elif key == ord("r") and image is not None:
                    roi = select_roi(image)
                    print(f"目标区域：{roi}")
                elif key in (ord("h"), ord("g"), ord("n")):
                    mode = {ord("h"): "hsv", ord("g"): "gray", ord("n"): "raw"}[key]
                    print(f"模式：{mode}")
                elif key == ord("s") and image is not None:
                    feature, _ = build_feature(image, roi, mode, settings)
                    if image.shape[:2] not in SUPPORTED_SHAPES:
                        raise ValueError("仅支持 1920x1080 或 1920x1200 截图；请使用项目截图接口")
                    name = validate_name(args.name or input("请输入特征名称（不带 .png）：").strip())
                    path = output_dir / f"{name}.png"
                    save_png(path, feature)
                    saved_path, saved_mode, saved_settings = path, mode, settings.copy()
                    print(f"已保存：{path}")
                    print_config(name, mode, settings)
                elif key == ord("t"):
                    if saved_path is None:
                        raise ValueError("请先按 S 保存特征图")
                    if args.test_image:
                        raw = cv2.imdecode(np.fromfile(str(args.test_image), dtype=np.uint8), cv2.IMREAD_COLOR)
                    else:
                        from whimbox.interaction.interaction_core import itt
                        raw = itt.capture()
                    test_image = normalize_capture(raw)
                    rate = match_saved_feature(saved_path, test_image, saved_mode, saved_settings)
                    print(f"{saved_path.name} 当前画面匹配度：{rate:.4f}")
            except (ValueError, FileExistsError, OSError, cv2.error) as exc:
                print(f"操作失败：{exc}")
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
