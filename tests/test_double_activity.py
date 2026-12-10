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

    def test_skip_option_skips_double_activity_for_selected_realms(self):
        prefs = {
            "double_priority": True,
            "default_monster": "不做",
            "default_bless": "不做",
            "material_cost": "不做",
        }
        messages = []
        with patch.object(bonus, "detect_active", return_value=["monster", "bless", "material"]), \
             patch.object(bonus, "_bonus_item") as bonus_item:
            steps = list(bonus.iter_energy_steps(self.plan, prefs, {}, lambda: False, messages.append))
        self.assertEqual([s for s, _ in steps], self.plan)
        bonus_item.assert_not_called()
        self.assertEqual(messages, [
            "魔物试炼：已设置不做，跳过双倍活动",
            "灵感迸发：已设置不做，跳过双倍活动",
            "超级激化：已设置不做，跳过双倍活动",
        ])

    def test_all_realms_skipped_without_weekly_never_opens_map(self):
        plan_without_weekly = self.plan[1:]
        prefs = {
            "double_priority": True,
            "default_monster": "不做",
            "default_bless": "不做",
            "material_cost": "不做",
        }
        with patch.object(bonus, "detect_active") as scan:
            steps = list(bonus.iter_energy_steps(plan_without_weekly, prefs, {}, lambda: False, lambda _: None))
        self.assertEqual([s for s, _ in steps], plan_without_weekly)
        scan.assert_not_called()
