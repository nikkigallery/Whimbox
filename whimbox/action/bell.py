from whimbox.common.keybind import keybind
from whimbox.interaction.interaction_core import itt


def ring_bell(stop_flag):
    """长按玩家设置的摇铃键；任务停止时提前结束等待。"""
    if stop_flag.is_set():
        return
    key = keybind.KEYBIND_BELL
    itt.key_down(key)
    try:
        stop_flag.wait(4)
    finally:
        itt.key_up(key)
