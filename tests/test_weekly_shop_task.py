import unittest
from unittest.mock import Mock, call, patch

from whimbox.task.shop_task import weekly_shop_task as shop
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH, TaskResult


class WeeklyShopTaskTest(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(shop.WeeklyShopTask)
        self.task.task_result = TaskResult()
        self.task.need_stop = Mock(return_value=False)
        self.task.log_to_gui = Mock()

    def test_claim_collector_and_multiple_gifts_until_search_ends(self):
        actions = Mock()
        actions.find.side_effect = [True, True, True, True, False, True, True, True, False]
        actions.skip.return_value = True
        with (patch.object(shop, "scroll_find_click", actions.find),
              patch.object(shop, "skip_get_award", actions.skip),
              patch.object(shop, "itt", actions.itt)):
            self.task.step1()
            self.task.step2()

        self.assertEqual([entry for entry in actions.mock_calls if entry[0] in ("find", "skip")], [
            call.find(shop.AreaShopMeauList, "收藏家之函"),
            call.find(shop.AreaShopItem, "领取", need_scroll=False), call.skip(),
            call.find(shop.AreaShopMeauList, "甄选礼包"),
            call.find(shop.AreaShopItem, "免费", hsv_limit=[(0, 0, 245), (180, 20, 255)]),
            call.find(shop.AreaDialog, "确认", need_scroll=False),
            call.find(shop.AreaDialog, "确认", need_scroll=False), call.skip(),
            call.find(shop.AreaShopItem, "免费", hsv_limit=[(0, 0, 245), (180, 20, 255)]),
            call.find(shop.AreaDialog, "确认", need_scroll=False), call.skip(),
            call.find(shop.AreaShopItem, "免费", hsv_limit=[(0, 0, 245), (180, 20, 255)]),
        ])
        self.assertIn("2 个", self.task.task_result.message)

    def test_already_claimed_is_not_an_error(self):
        with (patch.object(shop, "scroll_find_click", side_effect=[True, False, True, False]),
              patch.object(shop, "skip_get_award") as skip,
              patch.object(shop, "itt")):
            self.task.step1()
            self.task.step2()

        skip.assert_not_called()
        self.assertIn("0 个", self.task.task_result.message)

    def test_missing_collector_continues_to_free_gifts(self):
        with (patch.object(shop, "scroll_find_click", side_effect=[False, True, True, True, False]) as find,
              patch.object(shop, "skip_get_award", return_value=True) as skip,
              patch.object(shop, "itt")):
            self.assertIsNone(self.task.step1())
            self.task.step2()

        self.assertEqual(find.call_args_list[:2], [
            call(shop.AreaShopMeauList, "收藏家之函"),
            call(shop.AreaShopMeauList, "甄选礼包"),
        ])
        skip.assert_called_once_with()
        self.assertIn("1 个", self.task.task_result.message)

    def test_stop_during_collector_search_ends_task(self):
        self.task.need_stop.return_value = True
        with patch.object(shop, "scroll_find_click", return_value=False):
            self.assertEqual(self.task.step1(), STEP_NAME_FINISH)
        self.task.log_to_gui.assert_not_called()

    def test_missing_confirmation_ends_the_task_without_skipping_rewards(self):
        with (patch.object(shop, "scroll_find_click", side_effect=[True, True] + [False] * 4) as find,
              patch.object(shop, "skip_get_award") as skip,
              patch.object(shop, "itt")):
            self.assertEqual(self.task.step2(), STEP_NAME_FINISH)

        self.assertEqual(find.call_args_list[-4:], [call(shop.AreaDialog, "确认", need_scroll=False)] * 4)
        skip.assert_not_called()
        self.assertEqual(self.task.task_result.status, STATE_TYPE_FAILED)

    def test_uses_shared_shop_navigation(self):
        with (patch.object(shop, "ui_control") as ui,
              patch.object(shop, "scroll_find_click") as find):
            self.task.step_enter_shop()
        ui.goto_page.assert_called_once_with(shop.page_shop)
        find.assert_not_called()


if __name__ == "__main__":
    unittest.main()
