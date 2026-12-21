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


class JihuaEnergyCountTests(unittest.TestCase):
    def test_parse_jihua_units_supports_int_and_kg(self) -> None:
        from whimbox.task.daily_task.energy_count import parse_jihua_units

        self.assertEqual(parse_jihua_units("1"), 1)
        self.assertEqual(parse_jihua_units(" 12 "), 12)
        self.assertEqual(parse_jihua_units("1.0kg"), 1)
        self.assertEqual(parse_jihua_units(" 5.0KG "), 5)
        self.assertIsNone(parse_jihua_units("0"))
        self.assertIsNone(parse_jihua_units("abc"))

    def test_parse_jihua_energy_cost_extracts_cost_without_gain_confusion(self) -> None:
        from whimbox.task.daily_task.energy_count import parse_jihua_energy_cost

        self.assertEqual(parse_jihua_energy_cost("消耗 20"), 20)
        self.assertEqual(parse_jihua_energy_cost("消耗活跃能量10"), 10)
        self.assertEqual(parse_jihua_energy_cost("", "预计获得 100 消耗 20 点"), 20)
        self.assertIsNone(parse_jihua_energy_cost("预计获得 100", "预计获得 100"))

    def test_compute_jihua_desired_units(self) -> None:
        from whimbox.task.daily_task.energy_count import compute_jihua_desired_units

        self.assertEqual(compute_jihua_desired_units(120, 1, 10), 12)
        self.assertEqual(compute_jihua_desired_units(120, 1, 20), 6)
        self.assertEqual(compute_jihua_desired_units(120, 1, 5), 24)
        self.assertEqual(compute_jihua_desired_units(10, 1, 20), 1)

    def test_select_energy_count_material_uses_ocr_cost_and_respects_cap(self) -> None:
        from unittest.mock import patch
        from whimbox.task.daily_task.energy_count import (
            _JIHUA_PLUS_POS,
            select_energy_count,
        )

        # Case 1: 1 unit costs 40 energy (e.g. 流金蜜) -> target 120 energy needs 3 units (2 clicks)
        with (
            patch("whimbox.task.daily_task.energy_count.wait_until_appear", return_value=True),
            patch("whimbox.task.daily_task.energy_count._ocr_jihua_count", side_effect=[(1, "1"), (3, "3")]),
            patch("whimbox.task.daily_task.energy_count._ocr_area_upscaled", return_value="需消耗 40"),
            patch("whimbox.task.daily_task.energy_count.itt.move_and_click") as click,
        ):
            select_energy_count(12, material=True)
            self.assertEqual(click.call_count, 2)
            self.assertEqual(click.call_args_list[0].args[0], _JIHUA_PLUS_POS)

        # Case 2: Reaches single-material cap at 4 -> stops cleanly without switching
        with (
            patch("whimbox.task.daily_task.energy_count.wait_until_appear", return_value=True),
            patch(
                "whimbox.task.daily_task.energy_count._ocr_jihua_count",
                side_effect=[(1, "1"), (4, "4"), (4, "4")],
            ),
            patch("whimbox.task.daily_task.energy_count._ocr_area_upscaled", return_value="消耗 10"),
            patch("whimbox.task.daily_task.energy_count.itt.move_and_click") as click,
        ):
            select_energy_count(6, material=True)
            # 1 -> desired 6 (5 clicks) -> reads 4 -> clicks 2 -> reads 4 (unchanged, stops)
            self.assertEqual(click.call_count, 7)

        # Case 3: OCR fails -> falls back to legacy count - 1 clicks
        with (
            patch("whimbox.task.daily_task.energy_count.wait_until_appear", return_value=True),
            patch("whimbox.task.daily_task.energy_count._ocr_jihua_count", return_value=(None, "")),
            patch("whimbox.task.daily_task.energy_count._ocr_area_upscaled", return_value=""),
            patch("whimbox.task.daily_task.energy_count.itt.move_and_click") as click,
        ):
            select_energy_count(4, material=True)
            self.assertEqual(click.call_count, 3)

    def test_ocr_jihua_count_uses_rec_only_for_single_digit(self) -> None:
        from unittest.mock import patch
        import numpy as np
        from whimbox.task.daily_task.energy_count import _ocr_jihua_count

        dummy_patch = np.zeros((46, 146, 3), dtype=np.uint8)
        with (
            patch("whimbox.task.daily_task.energy_count.itt.capture", return_value=dummy_patch),
            patch("whimbox.task.daily_task.energy_count.ocr.get_all_texts", return_value="1") as mock_ocr,
        ):
            val, raw = _ocr_jihua_count()
            self.assertEqual(val, 1)
            self.assertEqual(raw, "1")
            self.assertEqual(
                mock_ocr.call_args.kwargs,
                {"mode": 1, "use_det": False, "use_cls": False, "use_rec": True},
            )
