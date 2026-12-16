import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from whimbox import dashboard


@contextmanager
def local_db():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {
        "whimbox.common.path_lib": SimpleNamespace(CONFIG_PATH=tmp)
    }):
        yield


class DashboardTests(unittest.TestCase):
    def test_old_ocr_suffixes_merge_without_changing_login_names(self):
        with local_db():
            with dashboard._database() as db:
                db.execute("PRAGMA user_version = 0")
                db.executemany("INSERT INTO completed VALUES ('2026-12-08',?,'任务')",
                               [("123456789",), ("12345678915",), ("local:12345678915",)])
                db.execute("INSERT INTO failed_steps VALUES ('2026-12-08','9876543210','家园')")
                db.execute("INSERT INTO login_uids VALUES ('12345678915','12345678915')")
            with dashboard._database() as db:
                self.assertEqual(sorted(db.execute("SELECT account FROM completed")),
                                 [("123456789",), ("local:12345678915",)])
                self.assertEqual(db.execute("SELECT account FROM failed_steps").fetchone(), ("987654321",))
                self.assertEqual(db.execute("SELECT login,uid FROM login_uids").fetchone(), ("12345678915", "123456789"))

    def test_login_history_moves_to_confirmed_uid_across_dates(self):
        with local_db():
            uid = "123456789"
            temp = dashboard.resolve_game_account("login-a")
            dashboard.record_step(temp, "商城", "failed")
            dashboard.record_step(uid, "商城", "success")
            dashboard.record_step(temp, "家园", "success")
            dashboard.record_step("local:login-b", "挖掘", "failed")
            with dashboard._database() as db:
                db.execute("INSERT INTO completed VALUES ('2020-01-01',?,'以前的任务')", (temp,))
            self.assertEqual(dashboard.resolve_game_account("login-a", uid), uid)
            self.assertEqual(dashboard.resolve_game_account("login-a"), uid)
            self.assertEqual(dashboard.resolve_game_account("login-a", uid), uid)
            self.assertEqual(dashboard.overview()["completed"], {uid: ["商城", "家园"]})
            self.assertEqual(dashboard.overview()["failed"], {"local:login-b": ["挖掘"]})
            with dashboard._database() as db:
                self.assertEqual(db.execute("SELECT account FROM completed WHERE day='2020-01-01'").fetchall(), [(uid,)])
            self.assertEqual(dashboard.resolve_game_account("login-b", "987654321"), "987654321")
            self.assertEqual(dashboard.overview()["failed"], {"987654321": ["挖掘"]})

    def test_ambiguous_login_is_not_used_to_guess_uid(self):
        with local_db():
            dashboard.resolve_game_account("same", "123456789")
            self.assertEqual(dashboard.resolve_game_account("same", "987654321"), "987654321")
            self.assertEqual(dashboard.resolve_game_account("same"), "local:same")
            self.assertEqual(dashboard.resolve_game_account("", "123456789"), "123456789")
            self.assertEqual(dashboard.resolve_game_account(""), "local:未识别账号")

    def test_zero_is_distinct_from_missing(self):
        payload = {"flag": 0, "info_from_gm": {"role_id": "123456789", "energy": 0, "cloth_num": 42},
                   "info_from_self": {"magic_ball_list": [
                       {"magic_ball_id": 123, "magic_ball_color": 1},
                       {"magic_ball_id": "123", "magic_ball_color": 1},
                       {"magic_ball_id": 123, "magic_ball_color": 0}]}}
        snap = dashboard.journal_snapshot(payload, {"role_name": "test"})
        self.assertEqual((snap["energy"], snap["sparkles"], snap["clothes"]), (0, 2, 42))
        self.assertIsNone(snap["wishes"])
        self.assertNotIn("magic_ball_list", json.dumps(snap))

    def test_sync_distinguishes_auth_from_transient_failures(self):
        from unittest.mock import MagicMock

        def reply(data, status=200):
            r = MagicMock()
            r.__enter__.return_value = r
            r.status_code = status
            r.iter_content.return_value = [json.dumps(data).encode()]
            return r

        for responses, expired in [
            ([reply({}, 401)], True),
            ([reply({"code": 17, "info": "token已失效"})], True),
            ([reply({"code": 0}), reply({"code": 17, "info": "未登录"})], True),
            ([reply({}), reply({}, 503)], False),
            ([reply({}), reply({"code": 17, "info": "服务器繁忙"})], False),
            ([reply({}), reply(["unexpected"])], False),
        ]:
            with self.subTest(expired=expired), patch("requests.post", side_effect=responses):
                with self.assertRaises(ValueError) as caught:
                    dashboard.sync_journal('{"token":"' + 'a' * 40 + '"}', '"12345"')
                self.assertEqual(isinstance(caught.exception, dashboard.JournalAuthExpired), expired)
                if not expired:
                    self.assertIsInstance(caught.exception, dashboard.JournalUnavailable)

    def test_optional_profile_outage_still_saves_fresh_energy_for_same_role(self):
        import requests
        from unittest.mock import MagicMock
        uid = "123456789"
        def reply(data):
            r = MagicMock(status_code=200)
            r.__enter__.return_value = r
            r.iter_content.return_value = [json.dumps(data).encode()]
            return r
        def note(energy):
            return reply({"flag":0,"info_from_gm":{"role_id":uid,"energy":energy},"info_from_self":{}})
        responses = [reply({"data":{"role":{"nickname":"暖暖","avatar":"//example.test/a","zone_id":"6"}}}),
                     note(10), requests.Timeout(), note(77)]
        with local_db(), patch("requests.post", side_effect=responses):
            for _ in range(2):
                dashboard.sync_journal('{"token":"' + 'a'*40 + '"}', '"12345"', "oversea:"+uid, "oversea")
            role, = dashboard.overview()["roles"]
            self.assertEqual((role["energy"], role["name"], role["avatar"], role["wishTimezone"]),
                             (77,"暖暖","https://example.test/a","America/Los_Angeles"))

    def test_notebook_api_logs_safe_reason_and_selects_correct_retry_policy(self):
        from loguru import logger
        from unittest.mock import MagicMock
        for code, msg, error, reason, safe_code in [
            (1801, "need login.", dashboard.JournalAuthExpired, "auth", "1801"),
            ("1801", "", dashboard.JournalAuthExpired, "auth", "1801"),
            (17, "Need login.", dashboard.JournalAuthExpired, "auth", "17"),
            (17, "请重新登录", dashboard.JournalAuthExpired, "auth", "17"),
            (19, "openid错误", dashboard.JournalAuthExpired, "auth", "19"),
            (23, "请求过于频繁", dashboard.JournalUnavailable, "rate_limit", "23"),
            (25, "服务器繁忙", dashboard.JournalUnavailable, "busy", "25"),
            ("sensitive", "sensitive", dashboard.JournalUnavailable, "other", "unknown"),
        ]:
            profile, note = MagicMock(), MagicMock()
            for res, data in ((profile, {}), (note, {"code":code, "msg":msg + " private-value"})):
                res.__enter__.return_value = res
                res.status_code = 200
                res.iter_content.return_value = [json.dumps(data).encode()]
            with self.subTest(reason=reason), patch("requests.post", side_effect=[profile, note]), patch.object(logger, "warning") as log:
                with self.assertRaises(error):
                    dashboard.sync_journal('{"token":"' + 'a'*40 + '"}', '"12345"')
                fmt, *args = log.call_args.args
                self.assertEqual(fmt.format(*args), f"美鸭梨手账 cn note/book/info: stage=api code={safe_code} reason={reason}")

    def test_daily_projection_at_reset_and_energy_cap(self):
        reset = 86400 * 20000 - 4 * 3600  # 04:00 UTC+8
        base = {"asOf": reset - 300, "energy": 128, "wishes": 500, "digFinishes": [reset + 1]}
        self.assertEqual(dashboard._daily_display(base, reset-1)["wishes"], 500)
        result = dashboard._daily_display(base, reset)
        self.assertEqual((result["energy"], result["wishes"], result["digStatus"]), (129, 0, "努力挖掘中！"))
        self.assertEqual(dashboard._daily_display(base, reset + 86400)["energy"], 350)
        self.assertEqual(dashboard._daily_display(base, reset + 1)["digStatus"], "挖掘已完成")
        self.assertEqual(base["energy"], 128)

    def test_account_card_and_dig_slots(self):
        p = {"flag": 0, "info_from_gm": {"role_id": "123456789", "dispatch": [
             {"text": "布布果"}, {"text": "占位符"}, {"text": ""}, {"text": "闪光粒子"}, {"text": "满满果"}]}, "info_from_self": {}}
        role = {"uid": 123456789, "nickname": "暖暖", "avatar": "//example.test/avatar.png"}
        snap = dashboard.journal_snapshot(p, role)
        self.assertEqual((snap["name"], snap["avatar"], snap["dig"]), ("暖暖", "https://example.test/avatar.png", 2))
        self.assertIsNone(dashboard.journal_snapshot(p, {**role, "uid": 987654321})["avatar"])

    def test_sparkle_parts_are_matched_by_item_and_color(self):
        cats = {"magic_ball_color_list": [{"flag": 7, "color_type": "蓝色"}],
                "magic_ball_item_list": [{"flag": i, "suit_flag": 1, "position_type": i,
                    "color_icons": [{"flag": 7, "url": ""}]} for i in (1, 3)],
                "magic_ball_suit_list": [{"flag": 1, "name": [{"lang": "zh-cn", "text": "套装"}]}]}
        row = dashboard.suit_matrix(cats, [{"magic_ball_id": "3", "magic_ball_color": 7}])[0]["rows"][0]
        self.assertEqual([c and c["owned"] for c in row["parts"]], [False, None, True])

    def test_overview_hides_legacy_ability_steps(self):
        with local_db():
            dashboard.completed("user", "开启化万相")
            dashboard.record_step("user", "开启常驻能力", "failed")
            dashboard.record_step("user", "开启幸福雪未融", "failed")
            dashboard.completed("user", "美鸭梨挖掘")
            result = dashboard.overview()
            self.assertEqual(result["completed"], {"user": ["美鸭梨挖掘"]})
            self.assertEqual(result["failed"], {})

    def test_logout_keeps_task_history_and_other_accounts(self):
        with local_db():
            with dashboard._database() as db:
                for uid in ("123456789", "987654321"):
                    db.execute("INSERT INTO roles VALUES (?,?)", (uid, json.dumps({"uid": uid})))
                    db.execute("INSERT INTO sparkle_details VALUES (?,?)", (uid, "[1]"))
            dashboard.completed("123456789", "挖掘")
            dashboard.forget_role("123456789")
            self.assertEqual(dashboard.sparkle_details("123456789"), [])
            self.assertEqual(dashboard.sparkle_details("987654321"), [1])
            self.assertEqual(dashboard.overview()["roles"], [{"uid": "987654321"}])
            self.assertIn("123456789", dashboard.overview()["completed"])

    def test_invalid_or_unsynced_role_never_becomes_empty_profile(self):
        for data in ({}, {"flag": 1, "info_from_gm": {"role_id": "123456789"}, "info_from_self": {}},
                     {"flag": 0, "info_from_gm": {}, "info_from_self": {}}):
            with self.assertRaises(ValueError):
                dashboard.journal_snapshot(data, {})

    def test_sync_keeps_multiple_roles_without_storing_credentials(self):
        from unittest.mock import MagicMock
        def response(payload):
            res = MagicMock()
            res.__enter__.return_value = res
            res.status_code = 200
            res.iter_content.return_value = [json.dumps(payload).encode()]
            return res
        flags = [response({"data": {"role": {"role_name": "A"}}}),
                 response({"flag": 0, "info_from_gm": {"role_id": "123456789"}, "info_from_self": {}}),
                 response({"data": {"role": {"role_name": "B"}}}),
                 response({"flag": 0, "info_from_gm": {"role_id": "987654321"}, "info_from_self": {}})]
        with local_db(), patch("requests.post", side_effect=flags):
            for _ in range(2):
                dashboard.sync_journal('{"token":"' + 'a' * 40 + '"}', '"12345"')
            rows = dashboard.overview()["roles"]
            self.assertEqual([(r["uid"], r["name"]) for r in rows], [("123456789", "A"), ("987654321","B")])
            self.assertNotIn('a' * 40, json.dumps(rows))

    def test_overseas_sync_uses_its_own_api_catalog_and_account_key(self):
        from unittest.mock import MagicMock
        uid = "123456789"
        hosts = []
        def reply(url, json=None, **kwargs):
            hosts.append((url, json["client_id"]))
            r = MagicMock()
            r.__enter__.return_value = r
            r.status_code = 200
            if url.endswith("suit/list"):
                r.json.return_value = {"data": {
                    "magic_ball_suit_list": [{"flag": 1, "name": "A"}],
                    "magic_ball_item_list": [{"suit_flag": 1, "flag": 2, "position_type": 1,
                                             "color_icons": [{"flag": 3}]}],
                    "magic_ball_color_list": [{"flag": 3, "color_type": "蓝色"}]}}
            else:
                data = ({"data": {"role": {"uid": uid, "zone_id": "6"}}} if url.endswith("info/get")
                        else {"flag": 0, "info_from_gm": {"role_id": uid}, "info_from_self": {"magic_ball_list": []}})
                from json import dumps
                r.iter_content.return_value = [dumps(data).encode()]
            return r
        with local_db(), patch("requests.post", side_effect=reply), patch.object(dashboard, "_catalog", {}):
            for region, host, cid, key in [
                ("cn", "myl-api.nuanpaper.com", 1106, uid),
                ("oversea", "pearpal-api.infoldgames.com", 1116, "oversea:" + uid),
            ]:
                result = dashboard.sync_journal('{"token":"' + 'a' * 40 + '"}', '"12345"', key, region)
                self.assertEqual(result["uid"], key)
                self.assertEqual(len(hosts), 3)
                self.assertTrue(all(url.startswith("https://" + host + "/") and client_id == cid
                                    for url, client_id in hosts))
                hosts.clear()
            self.assertEqual(len(dashboard.overview()["roles"]), 2)
            dashboard.forget_role("oversea:" + uid)
            self.assertTrue(dashboard.sparkle_details(uid))

    def test_failed_steps_visible_until_completed_for_same_account(self):
        with local_db():
            for account in ("123456789", "local:未识别账号"):
                dashboard.record_step(account, "领取商城奖励", "failed")
            dashboard.record_step("123456789", "美鸭梨挖掘", "success")
            state = dashboard.overview()
            self.assertEqual(state["failed"]["123456789"], ["领取商城奖励"])
            self.assertEqual(state["completed"]["123456789"], ["美鸭梨挖掘"])
            dashboard.record_step("123456789", "领取商城奖励", "success")
            self.assertEqual(dashboard.overview()["failed"], {"local:未识别账号": ["领取商城奖励"]})

    def test_records_survive_reopen_and_deduplicate_per_date_and_account(self):
        with local_db():
            self.assertTrue(dashboard.completed("123456789", "美鸭梨挖掘"))
            self.assertFalse(dashboard.completed("123456789", "美鸭梨挖掘"))
            dashboard.completed("local:未识别账号", "家园日常")
            with dashboard._database() as db:
                db.execute("INSERT INTO completed VALUES ('2001-01-01','123456789','旧任务')")
            self.assertEqual(dashboard.overview()["completed"],
                             {"123456789": ["美鸭梨挖掘"], "local:未识别账号": ["家园日常"]})

    def test_failed_reasons_and_step_order_preserved_and_cleared_on_success(self):
        with local_db():
            uid = "123456789"
            dashboard.record_step(uid, "体力分配 · 周本（心之突破）", "failed", "本周次数已用完")
            dashboard.record_step(uid, "体力分配 · 祝福闪光幻境（幽灵列车 · 1次）", "success")
            dashboard.record_step(uid, "体力分配 · 素材激化幻境（噗灵 · 消耗剩余）", "failed", "能量不足")
            state = dashboard.overview()
            self.assertEqual(
                state["step_order"][uid],
                [
                    "体力分配 · 周本（心之突破）",
                    "体力分配 · 祝福闪光幻境（幽灵列车 · 1次）",
                    "体力分配 · 素材激化幻境（噗灵 · 消耗剩余）",
                ],
            )
            self.assertEqual(
                state["failed_reasons"][uid],
                {
                    "体力分配 · 周本（心之突破）": "本周次数已用完",
                    "体力分配 · 素材激化幻境（噗灵 · 消耗剩余）": "能量不足",
                },
            )
            # Re-running and succeeding clears the failure reason
            dashboard.record_step(uid, "体力分配 · 周本（心之突破）", "success")
            state_after = dashboard.overview()
            self.assertNotIn("体力分配 · 周本（心之突破）", state_after["failed_reasons"].get(uid, {}))
