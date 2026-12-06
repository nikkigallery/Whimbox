"""
真·后台输入探针（绑定 PID → PostMessage 给 hwnd，不抢前台 / 不动真实光标）。

设计目标：验证「本次 PR 的实例绑定」能支撑真正的后台键鼠模拟——
即把输入定向到绑定到的那个窗口，且：
  (1) 不调用 set_foreground()（不偷走用户的前台窗口）
  (2) 不调用 SetCursorPos()（不挪动用户真实的鼠标光标）
  (3) 改用 win32gui.PostMessage 把 WM_KEYDOWN / WM_LBUTTONDOWN 直接塞给 hwnd

这与线上 interaction_core 的 before_operation 行为（每次点击前强制 set_foreground +
注入真实光标）形成对照。本脚本全程零前台/零光标干预，是判定“真后台”的关键。

用法：
  python tests/test_background_input.py            # 阶段A：不动前台/光标，游戏当前在前台（对照）
  python tests/test_background_input.py --bg       # 阶段A + 阶段B：阶段B 真把游戏切到后台再发消息
证据图存 tests/bg_input_out/
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import numpy as np
from PIL import ImageGrab
import win32api
import win32con
import win32gui

from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.platform.factory import get_window_manager

wm = get_window_manager()
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bg_input_out")
os.makedirs(OUT_DIR, exist_ok=True)

ESC_VK = win32con.VK_ESCAPE
ESC_SCAN = 0x01  # ESC 的扫描码；UE 游戏走 DirectInput，必须带扫描码


def bind_and_report() -> bool:
    print("[1] 绑定运行中的游戏实例 (auto_bind) ...")
    mode = HANDLE_OBJ.auto_bind()
    info = HANDLE_OBJ.get_binding_info()
    print("    模式:", mode, "绑定信息:", info)
    if not info.get("pid"):
        print("    !! 未检测到游戏实例，请先启动游戏。")
        return False
    return True


def get_rect():
    hwnd = HANDLE_OBJ.get_handle()
    pid = HANDLE_OBJ.pid
    left, top, width, height = wm.get_window_rect(hwnd, pid)
    print(f"[2] 窗口客户区(屏幕坐标): left={left} top={top} w={width} h={height}")
    if width == 0 or height == 0:
        raise RuntimeError("窗口几何为 0")
    return left, top, width, height


def capture(rect) -> "np.ndarray":
    left, top, width, height = rect
    img = ImageGrab.grab((left, top, left + width, top + height)).convert("RGB")
    return np.asarray(img, dtype=np.float32)


def save_png(arr, name):
    from PIL import Image
    path = os.path.join(OUT_DIR, name)
    Image.fromarray(np.clip(arr, 0, 255).astype("uint8")).save(path)
    print("    存图:", path)
    return path


def mean_abs_diff(a, b):
    return float(np.abs(a - b).mean())


def post_key(hwnd, vk, scan):
    """PostMessage 发键盘事件（不依赖前台/真实光标）。lParam 必须带扫描码。"""
    # keydown: repeat=1, scancode 在 16-23 位, 其它位 0
    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, (scan << 16) | 0x00000001)
    time.sleep(0.1)
    # keyup: 第 30、31 位置 1（previous=1, transition=1）
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, (scan << 16) | 0xC0000001)


def post_click(hwnd, cx, cy):
    """PostMessage 发鼠标左键（客户区坐标 cx,cy，不依赖前台/真实光标）。"""
    lparam = (cy << 16) | (cx & 0xFFFF)
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lparam)
    time.sleep(0.05)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
    time.sleep(0.1)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lparam)


def background_the_game(hwnd):
    """把游戏真正切到后台：把前台交给另一个可见窗口（优先记事本，其次任意非游戏窗口）。"""
    user32 = ctypes.windll.user32
    user32.AllowSetForegroundWindow(-1)  # ASFW_ANY，绕过前台锁

    target = None
    # 优先找记事本；找不到就挑任意可见、有标题、非游戏窗口
    candidates = []

    def enum_cb(h, _):
        if h == hwnd or not win32gui.IsWindowVisible(h):
            return True
        title = win32gui.GetWindowText(h)
        if not title:
            return True
        candidates.append((h, title))
        return True

    win32gui.EnumWindows(enum_cb, None)
    for h, t in candidates:
        if "记事本" in t or "Notepad" in t:
            target = (h, t)
            break
    if target is None and candidates:
        target = candidates[0]
    if target is None:
        print("    !! 没找到可当前台的其它窗口，切后台失败")
        return
    user32.SetForegroundWindow(target[0])
    time.sleep(0.3)
    fg = win32gui.GetForegroundWindow()
    print(f"    前台已交给: hwnd={target[0]} title={target[1][:40]!r}")
    print(f"    当前前台hwnd={fg} 游戏已后台={fg != hwnd}")


def fg_state(hwnd):
    fg = win32gui.GetForegroundWindow()
    return fg, fg == hwnd


def run_phase(name, hwnd, rect, fx, fy, mode):
    """mode: 'auto'=不碰前台只记录 | 'fg'=先把游戏设为前台(对照) | 'bg'=先把游戏切后台"""
    print(f"\n==== {name} (mode={mode}) ====")
    if mode == "fg":
        wm.set_foreground(hwnd, HANDLE_OBJ.pid, None)
        time.sleep(0.3)
    elif mode == "bg":
        background_the_game(hwnd)
        time.sleep(0.3)
    fg, is_fg = fg_state(hwnd)
    print(f"    发消息前瞬间: 前台hwnd={fg} 游戏在前台={is_fg}")

    cursor_before = win32api.GetCursorPos()
    cx, cy = int(fx * rect[2]), int(fy * rect[3])
    print(f"    PostMessage 目标 hwnd={hwnd} 点击客户区=({cx},{cy})")

    print("    [A] PostMessage ESC 打开菜单 ...")
    post_key(hwnd, ESC_VK, ESC_SCAN)
    time.sleep(1.2)
    b1 = capture(rect)
    save_png(b1, f"{name}_B1_after_esc.png")
    print(f"    diff(A,B1)={mean_abs_diff(run_phase._A, b1):.2f}")

    print("    保持 2 秒 ...")
    for i in range(2, 0, -1):
        time.sleep(1)
    b2 = capture(rect)
    save_png(b2, f"{name}_B2_menu_held.png")
    print(f"    diff(B1,B2)={mean_abs_diff(b1, b2):.2f}")

    print("    [B] PostMessage 点击左上角 ...")
    post_click(hwnd, cx, cy)
    time.sleep(1.2)
    c = capture(rect)
    save_png(c, f"{name}_C_after_click.png")
    print(f"    diff(B2,C)={mean_abs_diff(b2, c):.2f}")

    cursor_after = win32api.GetCursorPos()
    print(f"    真实光标: 前={cursor_before} 后={cursor_after} 未移动={cursor_before == cursor_after}")
    return b1, b2, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["auto", "fg", "bg"], default="auto",
                    help="auto=不碰前台只记录焦点; fg=先把游戏设为前台再发消息(对照); bg=先把游戏切后台再发消息(真后台)")
    ap.add_argument("--fx", type=float, default=0.04)
    ap.add_argument("--fy", type=float, default=0.05)
    args = ap.parse_args()

    if not bind_and_report():
        return
    rect = get_rect()
    hwnd = HANDLE_OBJ.get_handle()

    a = capture(rect)
    run_phase._A = a
    save_png(a, f"baseline_{args.mode}.png")

    run_phase(f"msg_{args.mode}", hwnd, rect, args.fx, args.fy, args.mode)

    print("\n==== 说明 ====")
    print("  判定以截图肉眼为准。diff≈0 表示游戏对 PostMessage 完全无反应。")
    print("  --fg 是对照组：焦点在手+消息注入 → 若仍无反应则 UE 彻底无视窗口消息；")
    print("  --bg 是真后台组：与 --fg 结果对比，定位失败在哪一层。")


if __name__ == "__main__":
    main()
