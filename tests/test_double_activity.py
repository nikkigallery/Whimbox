import unittest
from unittest.mock import patch

from whimbox.task.daily_task import double_activity as bonus


class DoubleActivityTests(unittest.TestCase):
    prefs = {"double_priority": True, "default_monster": "无畏心芒", "default_bless": "理想之城"}
    plan = [
        {"type": "weekly", "target": ["创造的空洞"], "count": 1},
        {"type": "monster", "target": "无畏心芒", "count": 3},
        {"type": "material", "target": "闪亮泡泡", "count": "remaining"},
    ]

    def test_read_quota(self):
        self.assertEqual(bonus.quota_from_text("material", "今日剩余高倍活跃能量30/120"), 30)
        self.assertEqual(bonus.quota_from_text("weekly", "本周剩余双倍奖励次数1/2"), 1)
        self.assertEqual(bonus.quota_from_text("bless", "今日双倍次数已用完"), 0)
        self.assertEqual(bonus.quota_from_text("monster", "今日剩余高倍次数0/3回流剩余双倍次数2/3"), 2)
        self.assertIsNone(bonus.quota_from_text("monster", "今日剩余次数3/3 活跃能量350/350"))

    def test_bonus_before_even_weekly_and_credit_once(self):
        item = dict(self.plan[1], bonus_energy=100, cost=20, count=2)
        credits = {}
        with patch.object(bonus, "detect_active", return_value=["monster"]), patch.object(bonus, "_bonus_item", return_value=item):
            sequence = bonus.iter_energy_steps(self.plan, self.prefs, credits, lambda: False, lambda _: None)
            self.assertEqual(next(sequence)[0], item)
            credits["monster", "无畏心芒"] = 2
            self.assertEqual([s for s, _ in sequence], [self.plan[0], dict(self.plan[1], count=1), self.plan[2]])

    def test_disabled_never_opens_map(self):
        with patch.object(bonus, "detect_active") as scan:
            steps = bonus.iter_energy_steps(self.plan, {"double_priority": False}, {}, lambda: False, print)
            self.assertEqual([s for s, _ in steps], self.plan)
            scan.assert_not_called()
