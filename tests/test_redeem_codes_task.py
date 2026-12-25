from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import whimbox.dashboard as dashboard
from whimbox.task.daily_task import redeem_codes_task as rc
from whimbox.task.task_template import STATE_TYPE_SUCCESS, STEP_NAME_FINISH, TaskResult

SAMPLE_WIKITEXT = """
{{#subobject:|平台=国服|兑换码=CNVALID1|期限=2026/12/31}}
{{#subobject:|平台=国服|兑换码=CNEXPIRED|期限=2025-01-01}}
{{#subobject:|平台=国际服|兑换码=GLOBALONLY|期限=2026/12/31}}
{{#subobject:|平台=全服|兑换码=ALLSERVER|期限=}}
"""


class RedeemCodesParserTests(unittest.TestCase):
    def test_parse_biliwiki_wikitext_filters_region_and_expiry(self):
        now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        cn_active, cn_expired = rc.parse_biliwiki_wikitext(SAMPLE_WIKITEXT, region="cn", now=now)
        self.assertEqual(cn_active, ["CNVALID1", "ALLSERVER"])
        self.assertIn("cnexpired", cn_expired)

        os_active, _ = rc.parse_biliwiki_wikitext(SAMPLE_WIKITEXT, region="oversea", now=now)
        self.assertEqual(os_active, ["GLOBALONLY", "ALLSERVER"])

    def test_parse_extra_codes_handles_separators_and_brackets(self):
        self.assertEqual(
            rc.parse_extra_codes("「CODE1」, CODE2; 测试码3"),
            ["CODE1", "CODE2", "测试码3"],
        )

    def test_parse_gachafeed_html_filters_active_and_expired(self):
        sample_html = (
            '<html><body>'
            '<script type="application/json">{"not": "list"}</script>'
            '<script type="application/json">'
            + json.dumps([
                {
                    "game": "infinitynikki",
                    "code": "GLOBALACTIVE",
                    "rewards": "Diamond ×520",
                    "expiresAt": "2026-12-31T15:59:00.000Z",
                    "status": "active",
                },
                {
                    "game": "infinitynikki",
                    "code": "GLOBALEXPIREDSTATUS",
                    "rewards": "Diamond ×100",
                    "expiresAt": "2026-12-31T15:59:00.000Z",
                    "status": "expired",
                },
                {
                    "game": "infinitynikki",
                    "code": "GLOBALEXPIREDDATE",
                    "rewards": "Diamond ×100",
                    "expiresAt": "2025-12-31T15:59:00.000Z",
                    "status": "active",
                },
            ])
            + "</script></body></html>"
        )
        now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        entries, expired = rc.parse_gachafeed_html(sample_html, now=now)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["code"], "GLOBALACTIVE")
        self.assertEqual(entries[0]["platform"], "国际服")
        self.assertEqual(entries[0]["reward"], "Diamond ×520")
        self.assertEqual(entries[0]["expires_at"], "2026/12/31 23:59:00")
        self.assertEqual(expired, {"globalexpiredstatus", "globalexpireddate"})


class RedeemCodesDashboardTests(unittest.TestCase):
    def test_detect_account_region_and_redeem_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("whimbox.common.path_lib.CONFIG_PATH", tmp):
                with dashboard._database() as db:
                    db.execute("INSERT INTO roles VALUES (?, ?)", ("oversea:100000001", json.dumps({"uid": "100000001"})))
                    db.execute("INSERT INTO roles VALUES (?, ?)", ("102750044", json.dumps({"uid": "102750044"})))

                self.assertEqual(dashboard.detect_account_region("100000001"), "oversea")
                self.assertEqual(dashboard.detect_account_region("102750044"), "cn")

                dashboard.record_redeem_code("102750044", "CNVALID1", "redeemed")
                dashboard.record_redeem_code("102750044", "OLD1", "expired", detail="已过期")
                self.assertEqual(
                    dashboard.get_redeemed_codes("102750044"),
                    {"cnvalid1": "redeemed", "old1": "expired"},
                )

                accounts = dashboard.list_redeem_accounts()
                self.assertEqual(
                    [(a["account"], a["region"]) for a in accounts],
                    [("102750044", "cn"), ("100000001", "oversea")],
                )

                self.assertTrue(dashboard.set_redeem_code_claimed("102750044", "NEWCODE", True))
                self.assertEqual(dashboard.get_redeemed_codes("102750044").get("newcode"), "redeemed")
                self.assertTrue(dashboard.set_redeem_code_claimed("102750044", "NEWCODE", False))
                self.assertNotIn("newcode", dashboard.get_redeemed_codes("102750044"))

    def test_list_redeem_codes_view_and_rpc_toggle(self):
        from whimbox.rpc_method_groups import handle_redeem_codes_method

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("whimbox.common.path_lib.CONFIG_PATH", tmp),
                patch.object(
                    rc,
                    "fetch_biliwiki_entries",
                    return_value=(
                        [
                            {"code": "CODE1", "platform": "国服", "expires_at": "2026/12/31", "reward": "钻石*100"},
                            {"code": "CODE2", "platform": "全服", "expires_at": "", "reward": "噗灵*10000"},
                        ],
                        set(),
                    ),
                ),
            ):
                dashboard.record_redeem_code("102750044", "CODE1", "redeemed")
                view = handle_redeem_codes_method(
                    "redeem_codes.list",
                    {"region": "cn", "account": "102750044"},
                )
                self.assertEqual(view["items"][0]["status"], "redeemed")
                self.assertTrue(view["items"][0]["claimed"])
                self.assertEqual(view["items"][1]["status"], "pending")
                self.assertFalse(view["items"][1]["claimed"])

                res = handle_redeem_codes_method(
                    "redeem_codes.set_claimed",
                    {"account": "102750044", "code": "CODE2", "claimed": True},
                )
                self.assertEqual(res["status"], "redeemed")
                view2 = handle_redeem_codes_method(
                    "redeem_codes.list",
                    {"region": "cn", "account": "102750044"},
                )
                self.assertTrue(view2["items"][1]["claimed"])

    def test_daily_wiki_cache_reuses_same_day_and_refreshes_on_demand_or_new_day(self):
        payload = json.dumps({"parse": {"wikitext": {"*": SAMPLE_WIKITEXT}}}).encode("utf-8")

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return payload

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("whimbox.common.path_lib.CONFIG_PATH", tmp),
                patch.object(rc.urllib.request, "urlopen", return_value=FakeResp()) as urlopen,
            ):
                entries1, _ = rc.fetch_biliwiki_entries(region="cn")
                entries2, _ = rc.fetch_biliwiki_entries(region="cn")
                self.assertEqual(urlopen.call_count, 1)
                self.assertEqual([e["code"] for e in entries1], [e["code"] for e in entries2])

                # 强制刷新会重新拉取
                rc.fetch_biliwiki_entries(region="cn", refresh=True)
                self.assertEqual(urlopen.call_count, 2)

                # 模拟跨天后自动重新拉取
                with patch("whimbox.dashboard.date") as mock_date:
                    mock_date.today.return_value.isoformat.return_value = "2099-01-01"
                    rc.fetch_biliwiki_entries(region="cn")
                self.assertEqual(urlopen.call_count, 3)

    def test_fetch_oversea_uses_gachafeed_and_caches_by_day(self):
        html = (
            '<script type="application/json">'
            + json.dumps([{
                "game": "infinitynikki",
                "code": "OVERSEATEST",
                "rewards": "Diamond ×100",
                "expiresAt": "2099-12-31T15:59:00.000Z",
                "status": "active",
            }])
            + "</script>"
        ).encode("utf-8")

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return html

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("whimbox.common.path_lib.CONFIG_PATH", tmp),
                patch.object(rc.urllib.request, "urlopen", return_value=FakeResp()) as urlopen,
            ):
                entries1, _ = rc.fetch_biliwiki_entries(region="oversea")
                entries2, _ = rc.fetch_biliwiki_entries(region="oversea")
                self.assertEqual(urlopen.call_count, 1)
                req_arg = urlopen.call_args[0][0]
                self.assertEqual(req_arg.full_url, rc.GACHAFEED_OVERSEA_REDEEM_URL)
                self.assertEqual([e["code"] for e in entries1], ["OVERSEATEST"])
                self.assertEqual([e["code"] for e in entries2], ["OVERSEATEST"])


class RedeemCodesTaskTests(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(rc.RedeemCodesTask)
        self.task.session_id = "test"
        self.task.account = "102750044"
        self.task.region = "cn"
        self.task.extra_codes = ""
        self.task.pending_codes = []
        self.task.last_use_at = 0.0
        self.task.task_result = TaskResult()
        self.task.need_stop = Mock(return_value=False)
        self.task.log_to_gui = Mock()

    def test_step1_skips_when_all_codes_already_recorded(self):
        with (
            patch.object(rc, "collect_candidate_codes", return_value=[("CODEA", False), ("CODEB", False)]),
            patch.object(rc, "get_redeemed_codes", return_value={"codea": "redeemed", "codeb": "expired"}),
        ):
            nxt = self.task.step1()

        self.assertEqual(nxt, STEP_NAME_FINISH)
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertIn("暂无待兑换的新兑换码", self.task.task_result.message)

    def test_step3_records_redeemed_used_and_expired_and_restores_clipboard(self):
        self.task.pending_codes = ["C1", "C2", "C3"]
        with (
            patch.object(rc, "get_clipboard_text", return_value=(True, "prev-clip")),
            patch.object(rc, "set_clipboard_text") as set_clip,
            patch.object(
                self.task,
                "_redeem_one",
                side_effect=[("redeemed", ""), ("already_used", "已兑换"), ("expired", "已过期")],
            ),
            patch.object(rc, "record_redeem_code") as rec,
            patch.object(self.task, "_modal_ready", return_value=False),
        ):
            self.task.step3()

        self.assertEqual(rec.call_count, 3)
        rec.assert_any_call("102750044", "C1", "redeemed")
        rec.assert_any_call("102750044", "C2", "already_used", detail="已兑换")
        rec.assert_any_call("102750044", "C3", "expired", detail="已过期")
        set_clip.assert_called_with("prev-clip")
        self.assertEqual(self.task.task_result.status, STATE_TYPE_SUCCESS)
        self.assertIn("成功兑换 1 个兑换码", self.task.task_result.message)


if __name__ == "__main__":
    unittest.main()
