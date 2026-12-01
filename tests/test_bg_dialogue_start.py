"""Tests for first-time NPC dialogue detection (Simplified + Traditional)."""
from __future__ import annotations

import unittest

import numpy as np

from whimbox.interaction.bg_dialogue_start import find_start_game_option


class FakeOcr:
    def __init__(self, mapping):
        self.mapping = mapping

    def detect_and_ocr(self, img):
        return self.mapping


class TestDialogueStart(unittest.TestCase):
    frame = np.zeros((800, 1280, 3), dtype=np.uint8)

    def test_traditional_option_found(self):
        ocr = FakeOcr({
            '自我想瞭解一下規則。': [859, 486, 1033, 512],
            '現在就開始遊戲吧！': [859, 522, 1032, 552],
            '我暂時不想玩遊戲。': [860, 565, 1031, 591],
        })
        result = find_start_game_option(self.frame, ocr=ocr)
        self.assertIsNotNone(result)
        cx, cy, text = result
        self.assertEqual(text, '現在就開始遊戲吧！')
        self.assertAlmostEqual(cx, 945, delta=2)
        self.assertAlmostEqual(cy, 537, delta=2)

    def test_simplified_option_found(self):
        ocr = FakeOcr({
            '我想了解一下规则。': [859, 486, 1033, 512],
            '现在就开始游戏吧！': [859, 522, 1032, 552],
            '我暂时不想玩这游戏。': [860, 565, 1031, 591],
        })
        result = find_start_game_option(self.frame, ocr=ocr)
        self.assertIsNotNone(result)
        self.assertEqual(result[2], '现在就开始游戏吧！')

    def test_no_start_option_returns_none(self):
        ocr = FakeOcr({
            '我想瞭解一下規則。': [859, 486, 1033, 512],
            '我暫時不想玩遊戲。': [860, 565, 1031, 591],
        })
        self.assertIsNone(find_start_game_option(self.frame, ocr=ocr))

    def test_empty_ocr_returns_none(self):
        self.assertIsNone(find_start_game_option(self.frame, ocr=FakeOcr({})))


if __name__ == '__main__':
    unittest.main()
