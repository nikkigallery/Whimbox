import unittest
from unittest.mock import patch

from whimbox.ui.page import TitlePage
from whimbox.ui.page_assets import page_dress, page_main
from whimbox.ui.ui import UI


class UIPageEntryDelayTests(unittest.TestCase):
    def test_delay_after_successful_entry(self):
        controller = UI()
        with patch.object(controller, "get_current_page", return_value=page_main), \
             patch.object(controller, "wait_for_page", return_value=True), \
             patch.object(controller, "ui_additional"), \
             patch("whimbox.ui.ui.itt") as interaction:
            controller.goto_page(page_dress)
        interaction.delay.assert_called_once_with(1.0, comment=f"等待{page_dress}页面可操作")

    def test_no_delay_when_already_on_page(self):
        controller = UI()
        with patch.object(controller, "get_current_page", return_value=page_dress), \
             patch("whimbox.ui.ui.itt") as interaction:
            controller.goto_page(page_dress)
        interaction.delay.assert_not_called()

    def test_title_page_can_configure_entry_delay(self):
        page = TitlePage("测试页面", enter_delay=0.5)
        self.assertEqual(page.enter_delay, 0.5)


if __name__ == "__main__":
    unittest.main()
