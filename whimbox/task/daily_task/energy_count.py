"""快速挑战弹窗的指定次数选择。坐标基于 1920×1080 截图。"""

from whimbox.common.cvars import ANCHOR_CENTER
from whimbox.interaction.interaction_core import itt
from whimbox.ui.ui_assets import ButtonBlessHuanjingNumMax, ButtonJihuaNumMax
from whimbox.common.utils.ui_utils import wait_until_appear_then_click


def select_energy_count(count: int | str, *, material: bool = False) -> None:
    if count == "remaining":
        button = ButtonJihuaNumMax if material else ButtonBlessHuanjingNumMax
        if not wait_until_appear_then_click(button):
            raise RuntimeError("未找到最大次数按钮")
        return
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 99:
        raise ValueError("次数必须为 1 到 99")
    if count == 1:
        return
    plus_y = 470 if material else 528
    for _ in range(count - 1):
        itt.move_and_click((1062, plus_y), anchor=ANCHOR_CENTER, delay=0.04)
        time.sleep(0.2)
