import copy
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from whimbox.common.energy_allocation import (
    DEFAULT_ITEMS, DEFAULT_MATERIAL_COST, SKIP_REALM_OPTION, default_level_options,
    energy_options, material_cost_options, normalize_energy_items, normalize_material_cost,
    realm_preferences,
)
from whimbox import rpc_method_groups
from whimbox.task.daily_task import energy_count
from whimbox.task.daily_task import all_in_one_task as dragon
from whimbox.task.daily_task.all_in_one_task import AllInOneTask, STEP_RESULT_SUCCESS
from whimbox.task.daily_task.zhaoxi_task import ZhaoxiTask
from whimbox.task.task_template import TaskResult
from whimbox.config.config import GlobalConfig


class EnergyAllocationTests(unittest.TestCase):
    def test_default_items(self):
        self.assertEqual(normalize_energy_items(DEFAULT_ITEMS), DEFAULT_ITEMS)

    def test_weekly_selection_is_not_capped_at_three(self):
        items = copy.deepcopy(DEFAULT_ITEMS)
        options = energy_options()
        options["weekly"] = [*options["weekly"], "新增周本"]
        items[0]["target"] = options["weekly"]
        with patch("whimbox.common.energy_allocation.energy_options", return_value=options):
            self.assertEqual(normalize_energy_items(items)[0]["target"], options["weekly"])

    def test_fixed_prefix_cannot_move(self):
        items = copy.deepcopy(DEFAULT_ITEMS)
        items[0], items[1] = items[1], items[0]
        with self.assertRaises(ValueError):
            normalize_energy_items(items)

    def test_remaining_only_last(self):
        items = copy.deepcopy(DEFAULT_ITEMS)
        items.append({"id": "extra", "type": "bless", "enabled": True,
                      "target": "福鸣之井", "count": 1})
        with self.assertRaises(ValueError):
            normalize_energy_items(items)
        items[3]["count"] = 2
        self.assertEqual(normalize_energy_items(items)[-1]["target"], "福鸣之井")

    def test_special_limits(self):
        items = copy.deepcopy(DEFAULT_ITEMS)
        items[0]["count"] = 2
        with self.assertRaises(ValueError):
            normalize_energy_items(items)
        items[0]["count"] = 1
        items[1]["count"] = 4
        with self.assertRaises(ValueError):
            normalize_energy_items(items)

    def test_material_cost_is_single_valid_choice(self):
        options = material_cost_options()
        self.assertEqual(options[:2], [SKIP_REALM_OPTION, DEFAULT_MATERIAL_COST])
        self.assertIn("星荧草", options)
        self.assertEqual(normalize_material_cost(SKIP_REALM_OPTION), SKIP_REALM_OPTION)
        self.assertEqual(normalize_material_cost("星荧草"), "星荧草")
        with self.assertRaises(ValueError):
            normalize_material_cost(["星荧草", "纽扣松果"])
        with self.assertRaises(ValueError):
            normalize_material_cost("不存在的材料")

    def test_skip_option_only_allowed_for_default_realm_preferences(self):
        options = energy_options()
        for kind in ("weekly", "monster", "bless", "material"):
            self.assertNotIn(SKIP_REALM_OPTION, options[kind])
        self.assertEqual(default_level_options("monster", options)[0], SKIP_REALM_OPTION)
        self.assertEqual(default_level_options("bless", options)[0], SKIP_REALM_OPTION)

        bad_items = copy.deepcopy(DEFAULT_ITEMS)
        bad_items[1]["target"] = SKIP_REALM_OPTION
        with self.assertRaises(ValueError):
            normalize_energy_items(bad_items)

        class FakeConfig:
            def __init__(self):
                self.values = {
                    ("OneDragonEnergyAllocation", "double_priority"): True,
                    ("OneDragonEnergyAllocation", "default_monster"): SKIP_REALM_OPTION,
                    ("OneDragonEnergyAllocation", "default_bless"): SKIP_REALM_OPTION,
                    ("OneDragonEnergyAllocation", "material_cost"): SKIP_REALM_OPTION,
                    ("OneDragonEnergyAllocation", "items"): copy.deepcopy(DEFAULT_ITEMS),
                }

            def get_bool(self, section, key, default=False):
                return bool(self.values.get((section, key), default))

            def get(self, section, key, default=None):
                return self.values.get((section, key), default)

            def set(self, section, key, value):
                self.values[(section, key)] = value

            def save(self):
                return True

        fake_config = FakeConfig()
        self.assertEqual(
            realm_preferences(fake_config),
            {
                "double_priority": True,
                "default_monster": SKIP_REALM_OPTION,
                "default_bless": SKIP_REALM_OPTION,
                "material_cost": SKIP_REALM_OPTION,
            },
        )
        with patch.object(rpc_method_groups, "global_config", fake_config):
            state = rpc_method_groups.handle_config_method("one_dragon.energy.get", {})
            self.assertEqual(state["default_monster"], SKIP_REALM_OPTION)
            self.assertEqual(state["default_bless"], SKIP_REALM_OPTION)
            self.assertEqual(state["material_cost"], SKIP_REALM_OPTION)
            self.assertEqual(state["options"]["default_monster"][0], SKIP_REALM_OPTION)
            self.assertEqual(state["options"]["default_bless"][0], SKIP_REALM_OPTION)
            self.assertEqual(state["options"]["material_cost"][0], SKIP_REALM_OPTION)
            self.assertNotIn(SKIP_REALM_OPTION, state["options"]["monster"])
            self.assertNotIn(SKIP_REALM_OPTION, state["options"]["bless"])

            result = rpc_method_groups.handle_config_method(
                "one_dragon.energy.update",
                {
                    "default_monster": SKIP_REALM_OPTION,
                    "default_bless": SKIP_REALM_OPTION,
                    "material_cost": SKIP_REALM_OPTION,
                },
            )
            self.assertEqual(result, {"ok": True})

    def test_jihua_task_falls_back_when_default_material_cost_is_skip(self):
        from whimbox.task.daily_task import jihua_task
        with patch.object(jihua_task.global_config, "get", return_value=SKIP_REALM_OPTION):
            task = jihua_task.JihuaTask(session_id="test", target_material="闪亮泡泡")
        self.assertEqual(task.cost_material, DEFAULT_MATERIAL_COST)

    def test_legacy_material_migration_keeps_custom_primary_only(self):
        with tempfile.TemporaryDirectory() as directory:
            config_file = os.path.join(directory, "config.json")
            with open(config_file, "w", encoding="utf-8") as file:
                json.dump({"OneDragon": {
                    "jihua_most": {"value": "false"},
                    "jihua_cost": {"value": "纽扣松果"},
                    "jihua_cost_2": {"value": "星荧草"},
                }}, file)
            config = object.__new__(GlobalConfig)
            config.config_file = config_file
            with patch("whimbox.config.config.CONFIG_PATH", directory):
                config._update_user_config()
            with open(config_file, encoding="utf-8") as file:
                migrated = json.load(file)
            self.assertEqual(migrated["OneDragonEnergyAllocation"]["material_cost"]["value"], "纽扣松果")
            self.assertNotIn("jihua_cost_2", migrated["OneDragon"])

    def test_challenge_count_uses_plus_button(self):
        with patch.object(energy_count.itt, "move_and_click") as click:
            energy_count.select_energy_count(3)
        self.assertEqual(click.call_count, 2)
        self.assertEqual(click.call_args.args[0], (1062, 528))

    def test_material_remaining_uses_max_button(self):
        with patch.object(energy_count, "wait_until_appear_then_click", return_value=True) as click:
            energy_count.select_energy_count("remaining", material=True)
        click.assert_called_once_with(energy_count.ButtonJihuaNumMax)

    def test_old_weekly_rows_merge_enabled_unique_targets(self):
        items = copy.deepcopy(DEFAULT_ITEMS)
        items[0].update(target="创造的空洞", enabled=False)
        for index, target in enumerate(["卷卷", "奇格格达", "卷卷"]):
            items.insert(3, {"id": f"extra-{index}", "type": "weekly", "enabled": True,
                             "target": target, "count": 1})
        merged = normalize_energy_items(items)
        self.assertTrue(merged[0]["enabled"])
        self.assertEqual(merged[0]["target"], ["卷卷", "奇格格达"])
        self.assertEqual(merged[1:], DEFAULT_ITEMS[1:])

    @patch('whimbox.task.daily_task.double_activity.detect_active', return_value=[])
    def test_one_dragon_passes_all_selected_weekly_targets_to_one_task(self, _detect):
        task = object.__new__(AllInOneTask)
        task.session_id = "test"
        selected = ["创造的空洞", "奇格格达", "卷卷"]
        task.energy_items = [{**DEFAULT_ITEMS[0], "target": selected}]
        task.default_step_states = {}
        task.step_errors = {}
        task.bless_sparkle_full = False
        task.need_stop = lambda: False
        task.log_to_gui = lambda message: None
        with patch.object(dragon.daily_task, "WeeklyRealmTask") as weekly:
            weekly.return_value.task_run.return_value = TaskResult()
            task.step_energy_allocation()
        weekly.assert_called_once_with(session_id="test", realm_target=selected)
        weekly.return_value.task_run.assert_called_once_with()

    @patch('whimbox.task.daily_task.double_activity.detect_active', return_value=[])
    def test_zhaoxi_reward_is_claimed_after_remaining_energy(self, _detect):
        task = object.__new__(AllInOneTask)
        task.session_id = "test"
        task.energy_items = copy.deepcopy(DEFAULT_ITEMS)
        task.energy_items[0]["enabled"] = False
        task.default_step_states = {}
        task.step_errors = {}
        task.bless_sparkle_full = False
        task.need_stop = lambda: False
        messages = []
        task.log_to_gui = lambda message: messages.append(message)
        calls = []

        def fake_task(kind, **kwargs):
            calls.append((kind, kwargs))
            return SimpleNamespace(task_run=lambda: TaskResult())

        with patch("whimbox.task.daily_task.MonsterTask", side_effect=lambda **kwargs: fake_task("monster", **kwargs)), \
             patch("whimbox.task.daily_task.ZhaoxiTask", side_effect=lambda **kwargs: fake_task("zhaoxi", **kwargs)), \
             patch("whimbox.task.daily_task.JihuaTask", side_effect=lambda **kwargs: fake_task("material", **kwargs)):
            task.step_energy_allocation()

        self.assertEqual([kind for kind, _ in calls], ["monster", "zhaoxi", "material", "zhaoxi"])
        self.assertEqual([kwargs.get("reward_phase") for kind, kwargs in calls if kind == "zhaoxi"],
                         ["prepare", "claim"])
        self.assertEqual(calls[1][1]["planned_realm_types"], {"monster", "material"})
        self.assertIn("体力分配：无畏心芒 3次", messages)
        self.assertIn("体力分配：闪亮泡泡 消耗剩余能量", messages)
        self.assertEqual(task.default_step_states["step_energy_allocation"], STEP_RESULT_SUCCESS)

    def test_zhaoxi_prepare_skips_reward_when_score_is_full(self):
        task = object.__new__(ZhaoxiTask)
        task.reward_phase = "prepare"
        task.energy_allocation_mode = True
        task.log_to_gui = lambda message: None
        with patch("whimbox.task.daily_task.zhaoxi_task.ui_control.goto_page"), \
             patch("whimbox.task.daily_task.zhaoxi_task.get_daily_score", return_value=500):
            self.assertEqual(task.step1(), "step6")
        self.assertEqual(task.step4(), "step6")


if __name__ == "__main__":
    unittest.main()
