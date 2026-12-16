import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

from whimbox.ability.cvar import ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW, ABILITY_NAME_SYLVAN_GLOW
from whimbox.action import snow, sylvan_glow
from whimbox.task.daily_task import all_in_one_task as dragon
from whimbox.task.navigation_task import auto_path_task as route
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_STOP, STATE_TYPE_SUCCESS, TaskResult


class PersistentAbilitiesTests(unittest.TestCase):
    def make_dragon(self, selected):
        task = object.__new__(dragon.AllInOneTask)
        task.session_id = "test"
        task.need_stop = Mock(return_value=False)
        task.change_account_enabled = False
        task.finish_actions = set()
        task.pre_custom_steps = task.post_custom_steps = []
        task.default_step_enabled = {}
        task.persistent_abilities = selected
        return task

    def test_configuration_and_hidden_step_order(self):
        task = self.make_dragon([])
        with patch.object(
            dragon.global_config,
            "get",
            return_value=["引蝶套（栖林沐光）", "姜饼人套（幸福雪未融）", "扇套（化万相）", "未知"],
        ):
            task.persistent_abilities = task._load_persistent_abilities()
        self.assertEqual(
            task.persistent_abilities,
            [ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW, ABILITY_NAME_SYLVAN_GLOW],
        )
        task._rebuild_step_order()
        index = task.step_order.index("step_dig")
        self.assertEqual(task.step_order[index + 1:index + 3], ["step_enable_persistent_abilities", "step_home_task"])
        self.assertFalse(any("step_enable_persistent_abilities" in step for step in dragon.DEFAULT_STEP_CONFIG))
        task.persistent_abilities = []
        task._rebuild_step_order()
        self.assertNotIn("step_enable_persistent_abilities", task.step_order)

    def test_one_dragon_initializes_and_enables_selected_abilities(self):
        task = self.make_dragon([ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW, ABILITY_NAME_SYLVAN_GLOW])
        calls = Mock()
        calls.init.return_value = (True, "ready")
        calls.fan.return_value.task_run.return_value = TaskResult()
        calls.snow.return_value.task_run.return_value = TaskResult()
        calls.sylvan.return_value.task_run.return_value = TaskResult()
        with (patch.object(dragon.ui_control, "ensure_page", calls.ensure_page),
              patch.object(dragon.ability_manager, "init_need_ability", calls.init),
              patch.object(dragon, "MagnetTask", calls.fan),
              patch.object(dragon, "SnowTask", calls.snow),
              patch.object(dragon, "SylvanGlowTask", calls.sylvan)):
            task.step_enable_persistent_abilities()
            self.assertEqual(calls.mock_calls, [
                call.ensure_page(dragon.page_main), call.init(task.persistent_abilities),
                call.fan(session_id="test"), call.fan().task_run(),
                call.snow(session_id="test"), call.snow().task_run(),
                call.sylvan(session_id="test"), call.sylvan().task_run(),
            ])
            calls.reset_mock()
            calls.fan.return_value.task_run.return_value = TaskResult(status=STATE_TYPE_STOP)
            task.step_enable_persistent_abilities()
            calls.snow.assert_not_called()
            calls.sylvan.assert_not_called()

    def test_route_snow_action_runs_only_outside_test_mode(self):
        task = object.__new__(route.AutoPathTask)
        task.session_id = "test"
        task.path_points = [SimpleNamespace(id=0, action=route.ACTION_SNOW, position=[10, 20])]
        task.curr_target_point_id = 0
        task.curr_position = None
        task.path_info = SimpleNamespace(test_mode=False)
        task.offset = 2
        task.check_stuck = Mock(return_value=False)
        task._handle_loop_segment_end = Mock(return_value=False)
        task.stop_move = task.change_to_walk = task.clear_stuck = task.log_to_gui = Mock()
        self.assertEqual(task.get_need_ability_list(), [ABILITY_NAME_SNOW])
        with (patch.object(route.nikki_map, "get_position", return_value=[10, 20]),
              patch.object(route.time, "sleep"),
              patch.object(snow, "SnowTask") as ability):
            ability.return_value.task_run.return_value = TaskResult()
            self.assertTrue(task.inner_step_update_target())
            ability.assert_called_once_with(session_id="test")
            ability.return_value.task_run.assert_called_once()
            ability.reset_mock()
            task.path_info.test_mode = True
            self.assertTrue(task.inner_step_update_target())
            ability.assert_not_called()

    def test_snow_task_verifies_last_activation_attempt(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                task = object.__new__(snow.SnowTask)
                task.need_stop = Mock(return_value=False)
                task.update_task_result = Mock()
                with (patch.object(snow, "ability_manager") as manager,
                      patch.object(snow, "itt") as interaction,
                      patch.object(snow.time, "sleep")):
                    manager.is_snow = False
                    interaction.get_img_existence.side_effect = [False, True, False, True, confirmed]
                    task.step1()
                    self.assertEqual(manager.is_snow, confirmed)
                    if confirmed:
                        task.update_task_result.assert_called_once_with(message="姜饼人开启成功")
                    else:
                        self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_FAILED)

    def test_sylvan_glow_badge_detection_and_classify(self):
        # 1080p 空背景帧：未开启时应判定为 inactive
        frame = np.full((1080, 1920, 4), (40, 80, 40, 255), dtype=np.uint8)
        with (patch.object(sylvan_glow.page_main, "is_current_page", return_value=True),
              patch.object(sylvan_glow.ability_manager, "check_current_ability", return_value=True)):
            self.assertEqual(sylvan_glow.classify_sylvan_glow_state(frame), "inactive")

            # 在衍生键正中位置绘制近白底块 + 内部深色字符空洞（1080p 下约 24x22 白块 + 8x10 字符）
            cx, cy = sylvan_glow._MAIN_CX, sylvan_glow._BADGE_ROW_Y
            frame[cy - 11:cy + 11, cx - 12:cx + 12] = (248, 248, 248, 255)
            frame[cy - 5:cy + 5, cx - 4:cx + 4] = (60, 60, 60, 255)
            self.assertEqual(sylvan_glow.classify_sylvan_glow_state(frame), "active")

    def test_sylvan_glow_skips_when_already_active(self):
        task = object.__new__(sylvan_glow.SylvanGlowTask)
        task.need_stop = Mock(return_value=False)
        task.update_task_result = Mock()
        with (patch.object(sylvan_glow, "ability_manager") as manager,
              patch.object(sylvan_glow, "itt") as interaction,
              patch.object(task, "_observe_state", return_value="active")):
            manager.is_sylvan_glow = False
            manager.change_ability.return_value = True
            task.step1()
            self.assertTrue(manager.is_sylvan_glow)
            interaction.right_click.assert_not_called()
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_SUCCESS)

    def test_sylvan_glow_activates_with_second_right_click_when_hud_hidden(self):
        task = object.__new__(sylvan_glow.SylvanGlowTask)
        task.need_stop = Mock(return_value=False)
        task.update_task_result = Mock()
        fake_now = [0.0]

        def monotonic():
            return fake_now[0]

        def sleep(dt):
            fake_now[0] += dt

        # 模拟演出动画开启：前 3.0s 主界面隐藏，补按第二次右键后回到主界面并连续 3 帧 active
        with (patch.object(sylvan_glow, "ability_manager") as manager,
              patch.object(sylvan_glow, "itt") as interaction,
              patch.object(sylvan_glow.time, "monotonic", side_effect=monotonic),
              patch.object(sylvan_glow.time, "sleep", side_effect=sleep),
              patch.object(task, "_observe_state", return_value="inactive"),
              patch.object(sylvan_glow.page_main, "is_current_page", side_effect=lambda *_a, **_k: fake_now[0] >= 3.0),
              patch.object(sylvan_glow, "classify_sylvan_glow_state", return_value="active")):
            manager.is_sylvan_glow = False
            manager.change_ability.return_value = True
            interaction.capture.return_value = np.zeros((10, 10, 4), dtype=np.uint8)
            task.step1()
            self.assertTrue(manager.is_sylvan_glow)
            self.assertEqual(interaction.right_click.call_count, 2)
            self.assertEqual(task.update_task_result.call_args.kwargs["status"], STATE_TYPE_SUCCESS)
