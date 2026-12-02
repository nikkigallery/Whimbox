"""提示音播放的副作用测试。

重点不是「有没有声音」，而是两件容易被忽略的事：
1. 播完必须 stop + close —— 否则 DirectShow 图一直活着，装了 LAV 会残留托盘图标；
2. open / play / close 必须在同一个线程 —— MCI 的别名是线程绑定的，
   跨线程 play 会返回 263（设备名无效）。
"""
from __future__ import annotations

import ctypes
import threading
import time
import unittest

from whimbox.common import sound


class FakeMci:
    """记录收到的 MCI 命令，按预设返回码/状态作答。"""

    def __init__(self, modes=("playing", "stopped"), open_rc=0, play_rc=0):
        self.cmds: list[tuple[str, int]] = []
        self.modes = list(modes)
        self.open_rc = open_rc
        self.play_rc = play_rc

    def __call__(self, cmd, buf, n, hwnd):
        self.cmds.append((cmd, threading.get_ident()))
        head = cmd.split()[0]
        if head == "open":
            return self.open_rc
        if head == "play":
            return self.play_rc
        if head == "status":
            if self.modes:
                buf.value = self.modes.pop(0)
            return 0
        return 0

    @property
    def verbs(self) -> list[str]:
        return [c.split()[0] for c, _ in self.cmds]


class TestPlaybackReleasesDevice(unittest.TestCase):
    def setUp(self):
        self._poll = sound._POLL_SEC
        sound._POLL_SEC = 0.001

    def tearDown(self):
        sound._POLL_SEC = self._poll

    def test_closes_device_after_finishing(self):
        fake = FakeMci(modes=("playing", "playing", "stopped"))
        sound._play_blocking(fake, "alias_1")
        self.assertEqual(fake.verbs[0], "open")
        self.assertEqual(fake.verbs[1], "play")
        self.assertEqual(fake.verbs[-2:], ["stop", "close"])

    def test_all_commands_share_one_thread(self):
        fake = FakeMci()
        sound._play_blocking(fake, "alias_2")
        self.assertEqual(len({tid for _, tid in fake.cmds}), 1)

    def test_open_failure_does_not_close_unopened_alias(self):
        fake = FakeMci(open_rc=263)
        sound._play_blocking(fake, "alias_3")
        self.assertEqual(fake.verbs, ["open"])

    def test_never_entering_play_state_still_releases(self):
        """设备一直不回 playing（音频设备被占用等）时不能死等，也要 close。"""
        fake = FakeMci(modes=["not ready"] * 200)
        old = sound._START_TIMEOUT_SEC
        sound._START_TIMEOUT_SEC = 0.02
        try:
            sound._play_blocking(fake, "alias_4")
        finally:
            sound._START_TIMEOUT_SEC = old
        self.assertEqual(fake.verbs[-2:], ["stop", "close"])

    def test_play_call_schedules_background_thread(self):
        fake = FakeMci()
        original = sound._mci
        sound._mci = lambda: fake
        try:
            ok = sound.play_game_finish_sound()
        finally:
            sound._mci = original
        if not ok:                      # 打包环境里没有音频文件时跳过
            self.skipTest("completion sound asset missing")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (not fake.cmds or fake.verbs[-1] != "close"):
            time.sleep(0.01)
        self.assertEqual(fake.verbs[-1], "close")

    def test_alias_is_unique_per_call(self):
        fake = FakeMci()
        original = sound._mci
        sound._mci = lambda: fake
        try:
            sound.play_game_finish_sound()
            time.sleep(0.05)
            sound.play_game_finish_sound()
        finally:
            sound._mci = original
        aliases = [c.split("alias ")[-1] for c, _ in fake.cmds if c.startswith("open")]
        if not aliases:
            self.skipTest("completion sound asset missing")
        self.assertEqual(len(aliases), len(set(aliases)))


if __name__ == "__main__":
    unittest.main()
