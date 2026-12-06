from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whimbox.map.mask import browser_login
from whimbox.map.mask.pearpal_regions import get_pearpal_region, normalize_pearpal_region

_FAKE_TOKEN = "d9a86cd9c721a4019c18ad393bbd3b932976cc3dhabcdef"
_FAKE_NID = "242146953"


class PearPalRegionTests(unittest.TestCase):
    def test_steam_region_shares_cn_backend(self):
        steam = get_pearpal_region("steam")
        cn = get_pearpal_region("cn")
        self.assertEqual(steam.api_base, cn.api_base)
        self.assertEqual(steam.client_id, 1106)
        self.assertEqual(steam.name, "steam")
        self.assertNotEqual(steam, cn)

    def test_unknown_region_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_pearpal_region("switch")


class BrowserLoginScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write_firefox_profile(self, token: str, nid: str) -> Path:
        ls_dir = (
            self.root
            / "Mozilla"
            / "Firefox"
            / "Profiles"
            / "test.default-esr"
            / "storage"
            / "default"
            / f"https+++{browser_login.MAP_HOST}"
            / "ls"
        )
        ls_dir.mkdir(parents=True)
        db_path = ls_dir / "data.sqlite"
        connection = sqlite3.connect(db_path)
        try:
            connection.execute("create table data (key text primary key, value blob)")
            connection.executemany(
                "insert into data (key, value) values (?, ?)",
                [
                    ("momoToken", f'{{"token":"{token}","time":1796132414136}}'.encode()),
                    ("momoNid", f'"{nid}"'.encode()),
                ],
            )
            connection.commit()
        finally:
            connection.close()
        return db_path

    def test_firefox_local_storage_is_read(self):
        token = _FAKE_TOKEN
        self._write_firefox_profile(token, _FAKE_NID)
        with mock.patch.dict(os.environ, {"APPDATA": str(self.root)}, clear=False):
            sessions = browser_login.find_map_login_sessions()
        self.assertEqual(len(sessions), 1)
        session = sessions[0]
        self.assertEqual(session.browser, "Firefox")
        self.assertEqual(session.nid_json, f'"{_FAKE_NID}"')
        self.assertIn(token, session.token_json)

    def test_chromium_leveldb_is_scanned(self):
        leveldb = (
            self.root
            / "Google"
            / "Chrome"
            / "User Data"
            / "Default"
            / "Local Storage"
            / "leveldb"
        )
        leveldb.mkdir(parents=True)
        payload = (
            b"_https://myl.nuanpaper.com\x00\x01momoToken\x00"
            + f'{{"token":"{_FAKE_TOKEN}"}}'.encode()
            + b"\x00momoNid\x00"
            + f'"{_FAKE_NID}"'.encode()
        )
        (leveldb / "000123.ldb").write_bytes(payload)
        with mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self.root), "APPDATA": str(self.root / "none")},
            clear=False,
        ):
            sessions = browser_login.find_map_login_sessions()
        self.assertEqual([s.browser for s in sessions], ["Chrome"])
        self.assertEqual(sessions[0].nid_json, f'"{_FAKE_NID}"')

    def test_missing_login_returns_empty(self):
        empty = self.root / "empty"
        empty.mkdir()
        with mock.patch.dict(
            os.environ, {"APPDATA": str(empty), "LOCALAPPDATA": str(empty)}, clear=False
        ):
            self.assertEqual(browser_login.find_map_login_sessions(), [])
            self.assertIsNone(browser_login.find_newest_map_login())


if __name__ == "__main__":
    unittest.main()
