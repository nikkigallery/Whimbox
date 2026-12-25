import unittest
from unittest.mock import Mock, patch

import numpy as np

from whimbox.task.daily_task import mail_task as mail
from whimbox.task.task_template import STATE_TYPE_FAILED, STATE_TYPE_SUCCESS, TaskResult


def _solid_hsv_bgr(h, s, v):
    hsv = np.full((38, 192, 3), (h, s, v), dtype=np.uint8)
    import cv2
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


class MailTaskTests(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(mail.MailTask)
        self.task.task_result = TaskResult()
        self.task.need_stop = Mock(return_value=False)
        self.task.log_to_gui = Mock()

    def test_available_claim_all_clicks_and_skips_award_popup(self):
        gold_bgr = _solid_hsv_bgr(20, 180, 220)
        with (
            patch.object(mail.itt, "ocr_and_detect_posi", return_value={"领取全部": [10, 10, 100, 40]}),
            patch.object(mail.itt, "capture", return_value=gold_bgr),
            patch.object(mail.AreaMailClaimAll, "click") as click_claim,
            patch.object(mail, "skip_get_award", return_value=True),
            patch.object(mail, "wait_until_appear", return_value=False),
            patch.object(mail.itt, "delay"),
        ):
            self.task.step2()

        click_claim.assert_called_once_with(target_box=[10, 10, 100, 40])
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "成功领取邮件奖励")

    def test_gray_claim_all_skips_without_clicking(self):
        gray_bgr = _solid_hsv_bgr(0, 20, 150)
        with (
            patch.object(mail.itt, "ocr_and_detect_posi", return_value={"领取全部": [10, 10, 100, 40]}),
            patch.object(mail.itt, "capture", return_value=gray_bgr),
            patch.object(mail.AreaMailClaimAll, "click") as click_claim,
        ):
            self.task.step2()

        click_claim.assert_not_called()
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "邮箱无奖励可领取")

    def test_empty_mailbox_skips_without_clicking(self):
        with (
            patch.object(mail.itt, "ocr_and_detect_posi", return_value={}),
            patch.object(mail.itt, "get_text_existence", return_value=True),
            patch.object(mail.AreaMailClaimAll, "click") as click_claim,
        ):
            self.task.step2()

        click_claim.assert_not_called()
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertEqual(self.task.task_result.message, "邮箱无奖励可领取")

    def test_popup_dismiss_failure_marks_failed(self):
        gold_bgr = _solid_hsv_bgr(20, 180, 220)
        with (
            patch.object(mail.itt, "ocr_and_detect_posi", return_value={"领取全部": [10, 10, 100, 40]}),
            patch.object(mail.itt, "capture", return_value=gold_bgr),
            patch.object(mail.AreaMailClaimAll, "click"),
            patch.object(mail, "skip_get_award", return_value=False),
        ):
            self.task.step2()

        self.assertEqual(self.task.task_result.status, STATE_TYPE_FAILED)


if __name__ == "__main__":
    unittest.main()
