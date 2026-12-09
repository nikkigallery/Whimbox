"""交互式 UI 特征制作工具：python -m whimbox.dev_tool.feature_studio --name IconExample。"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import keyword
import re

import cv2
import numpy as np


SUPPORTED_SHAPES = {(1080, 1920), (1200, 1920)}
AREA_ANCHORS = ("TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "LEFT_CENTER", "CENTER", "RIGHT_CENTER",
                "BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT", "NONE")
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


def _area_offset(shape, anchor):
    if shape[:2] not in SUPPORTED_SHAPES:
        raise ValueError("Area 坐标仅支持 1920×1080 或 1920×1200 截图")
    if anchor not in AREA_ANCHORS:
        raise ValueError(f"未知锚点：{anchor}")
    extra = shape[0] - 1080
    if anchor.startswith("BOTTOM_"):
        return extra
    return extra // 2 if anchor in ("CENTER", "LEFT_CENTER", "RIGHT_CENTER") else 0


def area_code(name, roi, shape, anchor):
    x, y, w, h = validate_roi(roi, shape)
    y -= _area_offset(shape, anchor)
    if keyword.iskeyword(validate_name(name)):
        raise ValueError("Area 名称不能是 Python 关键字")
    return f"{name} = Area(bounds={(x, y, x + w, y + h)}, anchor=ANCHOR_{anchor})"


def roi_from_bounds(text, shape, anchor):
    text = text.strip().replace("，", ",")
    if (text.startswith("(") and text.endswith(")")) or (text.startswith("[") and text.endswith("]")):
        text = text[1:-1].strip()
    parts = text.split(",") if "," in text else text.split()
    if len(parts) != 4 or not all(re.fullmatch(r"-?[0-9]+", p.strip()) for p in parts):
        raise ValueError("请输入四个整数：左, 上, 右, 下（不是左, 上, 宽, 高）")
    x1, y1, x2, y2 = map(int, parts)
    return validate_roi((x1, y1 + _area_offset(shape, anchor), x2 - x1, y2 - y1), shape)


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


def _match_feature(screenshot: np.ndarray, mode: str, settings: dict[str, int], **source) -> float:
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
    icon = ImgIcon(is_bbg=True, **source, **options)
    search = crop(screenshot, icon.cap_posi)
    if mode == "hsv":
        search = process_with_hsv_limit(search, *options["hsv_limit"])
    elif mode == "gray":
        search = cv2.cvtColor(search, cv2.COLOR_BGR2GRAY)
        _, search = cv2.threshold(search, *options["gray_limit"], cv2.THRESH_BINARY)
    if search.shape[0] < icon.image.shape[0] or search.shape[1] < icon.image.shape[1]:
        raise ValueError("测试截图尺寸小于特征模板")
    return float(similar_img(search, icon.image, ret_mode=IMG_RATE))


def match_saved_feature(path: Path, screenshot: np.ndarray, mode: str,
                        settings: dict[str, int]) -> float:
    return _match_feature(screenshot, mode, settings, path=str(path), name=path.stem)


def capture_game() -> np.ndarray:
    from whimbox.interaction.interaction_core import itt

    return normalize_capture(itt.capture())


def match_live_feature(image: np.ndarray, roi: tuple[int, int, int, int] | None,
                       mode: str, settings: dict[str, int]) -> float:
    feature, _ = build_feature(image, roi, mode, settings)
    return _match_feature(capture_game(), mode, settings, raw_image=feature, name="当前特征")


class _RoiViewport:
    def __init__(self, image: np.ndarray):
        self.image = image
        self.height, self.width = image.shape[:2]
        fit = min(1.0, 1280 / self.width, 720 / self.height)
        self.preview_width = max(1, round(self.width * fit))
        self.preview_height = max(1, round(self.height * fit))
        self.preview_size = (self.preview_width, self.preview_height)
        self.reset()

    def reset(self) -> None:
        self.zoom = 1.0
        self.left = self.top = 0.0

    def _view_size(self) -> tuple[int, int]:
        return max(1, round(self.width / self.zoom)), max(1, round(self.height / self.zoom))

    def _set_origin(self, left: float, top: float) -> None:
        w, h = self._view_size()
        self.left = min(max(0.0, left), self.width - w)
        self.top = min(max(0.0, top), self.height - h)

    def zoom_at(self, factor: float, x: int, y: int) -> None:
        w, h = self._view_size()
        fx, fy = x / self.preview_width, y / self.preview_height
        self.zoom = min(8.0, max(1.0, self.zoom * factor))
        new_w, new_h = self._view_size()
        self._set_origin(self.left + (w - new_w) * fx, self.top + (h - new_h) * fy)

    def pan(self, dx: int, dy: int) -> None:
        w, h = self._view_size()
        self._set_origin(self.left - dx * w / self.preview_width, self.top - dy * h / self.preview_height)

    def image_point(self, x: int, y: int) -> tuple[int, int]:
        w, h = self._view_size()
        ix = min(w - 1, max(0, int((x + 0.5) * w / self.preview_width)))
        iy = min(h - 1, max(0, int((y + 0.5) * h / self.preview_height)))
        return round(self.left) + ix, round(self.top) + iy

    def render(self, roi: tuple[int, int, int, int] | None) -> np.ndarray:
        left, top = round(self.left), round(self.top)
        w, h = self._view_size()
        view = self.image[top:top + h, left:left + w]
        interpolation = cv2.INTER_NEAREST if w <= self.preview_width else cv2.INTER_AREA
        preview = cv2.resize(view, self.preview_size, interpolation=interpolation)
        if roi is not None:
            x, y, rw, rh = roi
            sx, sy = self.preview_width / w, self.preview_height / h
            p1 = (round((x - left) * sx), round((y - top) * sy))
            p2 = (round((x + rw - left) * sx) - 1, round((y + rh - top) * sy) - 1)
            cv2.rectangle(preview, p1, p2, (0, 255, 0), 1)
        return preview


def select_roi(image: np.ndarray, roi=None) -> tuple[int, int, int, int] | None:
    title = "Select target - Wheel or +/-: zoom | Right drag: pan | Enter: confirm"
    viewport = _RoiViewport(image)
    start = pan_start = None
    dirty = False

    def on_mouse(event, x, y, flags, _userdata):
        nonlocal roi, start, pan_start, dirty
        if event == cv2.EVENT_MOUSEWHEEL and start is None and pan_start is None:
            delta = (flags >> 16) & 0xFFFF
            if delta:
                viewport.zoom_at(1.25 if delta < 0x8000 else 1 / 1.25, x, y)
                dirty = True
        elif event == cv2.EVENT_RBUTTONDOWN and start is None:
            pan_start = (x, y)
        elif event == cv2.EVENT_RBUTTONUP:
            pan_start = None
        elif event == cv2.EVENT_MOUSEMOVE and pan_start is not None:
            viewport.pan(x - pan_start[0], y - pan_start[1])
            pan_start = (x, y)
            dirty = True
        elif event == cv2.EVENT_LBUTTONDOWN and pan_start is None:
            start = viewport.image_point(x, y)
            roi = None
            dirty = True
        elif start is not None and event in (cv2.EVENT_MOUSEMOVE, cv2.EVENT_LBUTTONUP):
            ix, iy = viewport.image_point(x, y)
            x1, x2 = sorted((start[0], ix))
            y1, y2 = sorted((start[1], iy))
            roi = (x1, y1, x2 - x1 + 1, y2 - y1 + 1)
            if event == cv2.EVENT_LBUTTONUP:
                start = None
            dirty = True

    cv2.namedWindow(title, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
    try:
        cv2.resizeWindow(title, *viewport.preview_size)
        cv2.imshow(title, viewport.render(roi))
        cv2.setMouseCallback(title, on_mouse)
        while cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) >= 1:
            if dirty:
                cv2.imshow(title, viewport.render(roi))
                dirty = False
            key = cv2.waitKey(25) & 0xFF
            if key in (10, 13, 32):
                return roi
            if key in (27, ord("c")):
                return None
            if start is None and pan_start is None:
                if key == ord("0"):
                    viewport.reset()
                    dirty = True
                elif key in (ord("+"), ord("="), ord("-")):
                    viewport.zoom_at(1.25 if key != ord("-") else 1 / 1.25,
                                     viewport.preview_width // 2, viewport.preview_height // 2)
                    dirty = True
    finally:
        # 用户可能已经点了窗口关闭按钮。
        try:
            cv2.destroyWindow(title)
        except cv2.error:
            pass
    return None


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
    parser.add_argument("--name", help="保存时使用的特征名，例如 IconDailyRewardFeature1")
    parser.add_argument("--output-dir", type=Path, help="特征图输出目录")
    parser.add_argument("--area-anchor", choices=AREA_ANCHORS, default="TOP_LEFT", help="生成和预览 Area 的锚点，默认 TOP_LEFT")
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
    last_preview_error = None

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW, 1100, 650)
    cv2.namedWindow(CONTROLS, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(CONTROLS, 520, 320)
    for name, initial, maximum in TRACKBARS:
        cv2.createTrackbar(name, CONTROLS, initial, maximum, lambda _value: None)
    print("C 截图并自动存原图 | R 框选 | H HSV | G 灰度 | N 原色 | S 保存 | T 实时测试（可重复） | Q 退出")
    print("框选窗口可拖大：滚轮或 +/- 缩放，右键拖动平移，0 恢复全图，Enter 确认，Esc 取消。")
    print("选取 ROI 后调节阈值；预览中白色为保留像素。保存时黑底以外保留原色。")
    print(f"A 输出现有选区的 Area 代码 | B 从终端输入 Area 坐标并预览 | Area 锚点：{args.area_anchor}")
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
                    cv2.rectangle(canvas, (x, y), (x + w - 1, y + h - 1), (0, 255, 0), 1)
            cv2.imshow(WINDOW, canvas)
            key = cv2.waitKey(50) & 0xFF
            if key in (ord("q"), 27):
                break
            try:
                if key == ord("c"):
                    image = capture_game()
                    roi = None
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    shot_path = snapshot_dir / f"{stamp}.png"
                    save_png(shot_path, image)
                    print(f"原图已保存：{shot_path}，尺寸 {image.shape[1]}x{image.shape[0]}")
                elif key == ord("r") and image is not None:
                    selected = select_roi(image, roi)
                    if selected is not None:
                        roi = selected
                        print(f"目标区域（左, 上, 宽, 高）：{roi}")
                elif key in (ord("a"), ord("b")):
                    if image is None:
                        raise ValueError("请先按 C 截图或用 --image 加载截图")
                    if key == ord("a"):
                        validate_roi(roi, image.shape)
                        name = args.name or input("请输入 Area 名称（默认 AreaExample）：").strip() or "AreaExample"
                        print(area_code(name, roi, image.shape, args.area_anchor))
                    else:
                        bounds = input("请输入 Area bounds（左, 上, 右, 下）：")
                        roi = roi_from_bounds(bounds, image.shape, args.area_anchor)
                        mode = "raw"
                        print("已在原图标出范围；按 R 可放大或调整。")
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
                    print(f"已保存：{path}")
                    print_config(name, mode, settings)
                elif key == ord("t"):
                    if image is None:
                        raise ValueError("请先按 C 截图、按 R 框选目标")
                    rate = match_live_feature(image, roi, mode, read_settings())
                    print(f"当前游戏画面匹配度：{rate:.4f}")
            except (ValueError, FileExistsError, OSError, cv2.error) as exc:
                print(f"操作失败：{exc}")
    finally:
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
