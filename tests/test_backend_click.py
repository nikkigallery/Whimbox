"""
后台鼠标点击实测脚本（仅依赖 handle_lib + win32 + PIL，无需 cv2）。

用途：验证「本次 PR 新增的实例绑定」能把下游鼠标交互喂对——即绑定到某个
游戏实例后，后端真的能在游戏窗口客户区点击并让游戏产生可见反应。

设计要点：
- 不写死像素坐标，用「客户区百分比」(fx, fy) 定位，分辨率无关。
- 用截图前后平均像素差判断菜单开/关，而不是赌固定坐标。
- 默认只做只读探针（绑定 + 窗口几何 + 存一张基线图），不碰鼠标键盘；
  加 --click 才真正注入 ESC + 左键。

用法：
  python tests/test_backend_click.py            # 只读探针
  python tests/test_backend_click.py --click    # 真正点（会抢前台/挪鼠标）
  python tests/test_backend_click.py --click --fx 0.05 --fy 0.06  # 自定义点击点
"""
from __future__ import annotations

import argparse
import os
import sys
import time

# 把项目根加入 sys.path，确保 whimbox 可导入（必须在 import whimbox 之前）
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# ---- 仅引入轻量依赖（避免 import cv2 的重链）----
import numpy as np
from PIL import ImageGrab
import win32api
import win32con

# handle_lib 是本次 PR 新增绑定逻辑所在模块（被测对象）
from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.platform.factory import get_window_manager

wm = get_window_manager()
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "click_test_out")
os.makedirs(OUT_DIR, exist_ok=True)


def bind_and_report() -> bool:
    """绑定一个运行中的游戏实例，并打印绑定信息（本次 PR 新增代码）。"""
    print("[1] 绑定运行中的游戏实例 (auto_bind) ...")
    try:
        mode = HANDLE_OBJ.auto_bind()  # 新增方法
    except Exception as exc:  # noqa: BLE001
        print("    auto_bind 异常:", exc)
        return False
    info = HANDLE_OBJ.get_binding_info()
    print("    模式:", mode)
    print("    绑定信息:", info)
    if not info.get("pid"):
        print("    !! 未检测到任何游戏实例，请先启动游戏（国服/国际服等）。")
        return False
    return True


def get_rect():
    hwnd = HANDLE_OBJ.get_handle()
    pid = HANDLE_OBJ.pid
    left, top, width, height = wm.get_window_rect(hwnd, pid)
    print(f"[2] 窗口客户区(屏幕坐标): left={left} top={top} w={width} h={height}")
    if width == 0 or height == 0:
        raise RuntimeError("窗口几何为 0，可能窗口已最小化或句柄失效")
    return left, top, width, height


def capture_region(rect) -> "np.ndarray":
    left, top, width, height = rect
    img = ImageGrab.grab((left, top, left + width, top + height)).convert("RGB")
    return np.asarray(img, dtype=np.float32)


def save_png(arr, name):
    from PIL import Image
    path = os.path.join(OUT_DIR, name)
    Image.fromarray(np.clip(arr, 0, 255).astype("uint8")).save(path)
    print("    存图:", path)
    return path


def mean_abs_diff(a, b) -> float:
    return float(np.abs(a - b).mean())


def click_client(rect, fx: float, fy: float):
    """在客户区 (fx, fy) 百分比处点击（复刻 interaction_normal 的坐标数学）。"""
    left, top, width, height = rect
    cx, cy = int(fx * width), int(fy * height)
    sx, sy = wm.client_to_screen(HANDLE_OBJ.get_handle(), cx, cy)
    print(f"[click] 客户区({cx},{cy}) -> 屏幕({sx},{sy})")
    wm.set_foreground(HANDLE_OBJ.get_handle(), HANDLE_OBJ.pid, None)
    time.sleep(0.15)
    win32api.SetCursorPos((sx, sy))
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.08)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def press_esc():
    wm.set_foreground(HANDLE_OBJ.get_handle(), HANDLE_OBJ.pid, None)
    time.sleep(0.15)
    # 必须带扫描码 0x01：UE 引擎游戏走 DirectInput，只发 VK 不发扫描码会被无视
    win32api.keybd_event(win32con.VK_ESCAPE, 0x01, 0, 0)
    time.sleep(0.08)
    win32api.keybd_event(win32con.VK_ESCAPE, 0x01, win32con.KEYEVENTF_KEYUP, 0)


def safe_probe():
    print("==== 只读探针（不注入任何鼠标/键盘）====")
    if not bind_and_report():
        return
    rect = get_rect()
    a = capture_region(rect)
    save_png(a, "A_baseline.png")
    print("    探针完成：绑定 + 窗口几何 + 基线截图均正常。")


def click_test(fx: float, fy: float, hold: float = 2.0):
    print("==== 真实点击测试（会抢前台 / 挪鼠标 / 改变游戏状态）====")
    if not bind_and_report():
        return
    rect = get_rect()
    a = capture_region(rect)
    save_png(a, "A_baseline.png")

    print("[3] 按 ESC 打开暂停菜单 ...")
    press_esc()
    time.sleep(1.5)
    b1 = capture_region(rect)
    save_png(b1, "B1_after_esc.png")
    print(f"    diff(A,B1)={mean_abs_diff(a, b1):.2f}")

    print(f"[4] 保持菜单打开 {hold:.0f} 秒（请肉眼确认菜单稳定显示，没有自动消失）...")
    for i in range(int(hold), 0, -1):
        time.sleep(1)
        print(f"    菜单保持中... {i}s", flush=True)
    b = capture_region(rect)
    save_png(b, "B2_menu_held.png")
    d_hold = mean_abs_diff(b1, b)
    print(f"    diff(B1,B2)={d_hold:.2f}  （小=菜单稳定开着；大=菜单自己消失/动画未结束）")

    print(f"[5] 点击客户区 ({fx:.0%},{fy:.0%}) 处的关闭/返回 ...")
    click_client(rect, fx, fy)
    time.sleep(1.2)
    c = capture_region(rect)
    save_png(c, "C_after_click.png")
    d_bc = mean_abs_diff(b, c)
    print(f"    diff(B2,C)={d_bc:.2f}  （大=点击把菜单关掉了）")

    print("\n==== 结论参考 ====")
    print("  判定以截图肉眼为准：B1/B2 应是菜单打开（背景模糊+美鸭梨标题），C 应是回到大世界。")
    if d_hold < 8 and d_bc > 8:
        print("  ✅ 菜单稳定打开 → 鼠标点击成功关闭 → 交互链路 OK")
    elif d_hold >= 8:
        print("  ⚠️ 菜单未稳定保持：可能自动消失或动画未结束，请看 B1/B2 两图对比")
    else:
        print("  ⚠️ 点击后画面没变化：坐标可能没命中关闭/返回，调 --fx/--fy 再试")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--click", action="store_true", help="真正注入 ESC + 左键（默认只做只读探针）")
    ap.add_argument("--fx", type=float, default=0.04, help="点击点 x 百分比 (0~1)")
    ap.add_argument("--fy", type=float, default=0.05, help="点击点 y 百分比 (0~1)")
    ap.add_argument("--hold", type=float, default=2.0, help="菜单打开后保持秒数（让你肉眼确认）")
    args = ap.parse_args()

    if args.click:
        click_test(args.fx, args.fy, args.hold)
    else:
        safe_probe()


if __name__ == "__main__":
    main()
