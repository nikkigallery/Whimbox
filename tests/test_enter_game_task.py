import unittest
from unittest.mock import Mock, patch

from whimbox.task.common_task import enter_game_task


class EnterGameTaskTests(unittest.TestCase):
    def test_stops_clicking_when_loading_or_main_page_is_detected(self):
        for feature, clicks in (
            (enter_game_task.IconUILoading, 0),
            (enter_game_task.IconPageMainFeature, 65),
        ):
            with self.subTest(feature=feature):
                task = object.__new__(enter_game_task.EnterGameTask)
                task.need_stop = Mock(return_value=False)
                run_count = 0

                def sleep(_):
                    nonlocal run_count
                    run_count += 1
                    self.assertLessEqual(run_count, clicks + 1)

                with patch.object(enter_game_task, "itt") as interaction, \
                     patch.object(enter_game_task, "AreaLoginOCR"), \
                     patch.object(enter_game_task.time, "sleep", side_effect=sleep):
                    interaction.ocr_and_detect_posi.return_value = {
                        "点击进入游戏": object(),
                    }
                    interaction.get_img_existence.side_effect = (
                        lambda icon: icon is feature and run_count > clicks
                    )
                    task.step_enter_game()
                    self.assertEqual(interaction.move_and_click.call_count, clicks)

    def test_stop_during_wait_prevents_next_click(self):
        task = object.__new__(enter_game_task.EnterGameTask)
        task.need_stop = Mock(side_effect=[False, False, True])
        with patch.object(enter_game_task, "itt") as interaction, \
             patch.object(enter_game_task, "AreaLoginOCR"), \
             patch.object(enter_game_task.time, "sleep"):
            interaction.ocr_and_detect_posi.return_value = {
                "点击进入游戏": object(),
            }
            task.step_enter_game()
            interaction.move_and_click.assert_not_called()
