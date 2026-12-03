"""从本机浏览器的 Local Storage 里取回美鸭梨（myL）登录态。

Steam 客户端没有独立的网页登录入口：游戏内点「没鸭梨地图」会用
``clientid=1106&platId=90`` 打开国服页面，并在 URL 里带上 ``nid/token``，
页面登录成功后立刻用 ``history.replaceState`` 把参数从地址栏抹掉。
因此用户只能看到"自动登录"，而奇想盒拿不到参数。

好在网页把凭证写进了 ``localStorage`` 的 ``momoToken`` / ``momoNid``，
而 Chromium / Firefox 的 Local Storage **不做加密**，所以可以只读地
把这两个值取出来交给后端 ``map_mask.submit_pearpal_login``。

本模块只做本地只读解析：不联网、不写任何浏览器文件。
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from whimbox.common.logger import logger

MAP_HOST = "myl.nuanpaper.com"
OVERSEA_HOST = "pearpal.infoldgames.com"

_TOKEN_VALUE = re.compile(r'"token"\s*:\s*"([A-Za-z0-9._~+/=\-]{8,600})"')
_DIGITS_NEAR = re.compile(r"\d{6,20}")
_MAX_LEVELDB_FILE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class BrowserLoginSession:
    """One browser profile that already holds a myL login."""

    browser: str
    profile: str
    token_json: str
    nid_json: str
    updated_at: float
    source_path: str


def _decode_value(raw: object) -> str:
    if isinstance(raw, str):
        return raw
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    data = bytes(raw)
    for encoding in ("utf-8", "utf-16-le", "utf-16-be"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text and "\x00" not in text:
            return text
    return data.decode("utf-8", "ignore").replace("\x00", "")


def _sqlite_rows(path: Path) -> dict[str, str]:
    """Read a Firefox ``data.sqlite`` through a temp copy (the file may be locked)."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="whimbox-ff-ls-"))
    try:
        target = tmp_dir / "data.sqlite"
        shutil.copy2(path, target)
        wal = path.with_name(f"{path.name}-wal")
        if wal.exists():
            shutil.copy2(wal, tmp_dir / "data.sqlite-wal")
        connection = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True)
        try:
            rows = connection.execute("select key, value from data").fetchall()
        finally:
            connection.close()
    except Exception as exc:  # corrupt / locked / schema drift
        logger.debug(f"[browser-login] read {path} failed: {exc}")
        return {}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    result: dict[str, str] = {}
    for key, value in rows:
        if isinstance(key, (bytes, bytearray)):
            key = _decode_value(key)
        if isinstance(key, str):
            result[key.strip()] = _decode_value(value)
    return result


def _firefox_sources() -> Iterable[tuple[str, Path]]:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    root = Path(appdata) / "Mozilla" / "Firefox" / "Profiles"
    if not root.is_dir():
        return
    for profile in sorted(root.iterdir()):
        if not profile.is_dir():
            continue
        storage = profile / "storage" / "default"
        if not storage.is_dir():
            continue
        for origin in (MAP_HOST, OVERSEA_HOST):
            sqlite_path = storage / f"https+++{origin}" / "ls" / "data.sqlite"
            if sqlite_path.is_file():
                yield profile.name, sqlite_path


def _chromium_roots() -> list[tuple[str, Path]]:
    local = os.environ.get("LOCALAPPDATA")
    roaming = os.environ.get("APPDATA")
    roots: list[tuple[str, Path]] = []
    if local:
        base = Path(local)
        roots.extend(
            [
                ("Chrome", base / "Google" / "Chrome" / "User Data"),
                ("Edge", base / "Microsoft" / "Edge" / "User Data"),
                ("Brave", base / "BraveSoftware" / "Brave-Browser" / "User Data"),
                ("Vivaldi", base / "Vivaldi" / "User Data"),
                ("Chromium", base / "Chromium" / "User Data"),
            ]
        )
    if roaming:
        base = Path(roaming)
        roots.extend(
            [
                ("360极速", base / "360Chrome" / "Chrome" / "User Data"),
                ("360安全", base / "360se6" / "User Data"),
                ("QQ浏览器", base / "Tencent" / "QQBrowser" / "User Data"),
            ]
        )
    return [(name, root) for name, root in roots if root.is_dir()]


def _chromium_sources() -> Iterable[tuple[str, str, Path]]:
    for browser, root in _chromium_roots():
        for profile_dir in sorted(root.iterdir()):
            if not profile_dir.is_dir():
                continue
            leveldb = profile_dir / "Local Storage" / "leveldb"
            if not leveldb.is_dir():
                continue
            for item in sorted(leveldb.glob("*")):
                if item.suffix not in {".ldb", ".log"} or not item.is_file():
                    continue
                yield browser, profile_dir.name, item


def _scan_leveldb(item: Path) -> tuple[str, str] | None:
    try:
        if item.stat().st_size > _MAX_LEVELDB_FILE_BYTES:
            return None
        raw = item.read_bytes()
    except OSError as exc:
        logger.debug(f"[browser-login] read {item} failed: {exc}")
        return None
    if b"momoToken" not in raw and b"m\x00o\x00m\x00o\x00T\x00o\x00k\x00e\x00n" not in raw:
        return None
    views = [raw.decode("latin-1")]
    try:
        views.append(raw.decode("utf-16-le"))
    except UnicodeDecodeError:
        pass
    for text in views:
        token_match = _TOKEN_VALUE.search(text)
        if not token_match:
            continue
        key_at = text.find("momoNid")
        nid = ""
        if key_at >= 0:
            digits = _DIGITS_NEAR.search(text[key_at : key_at + 80])
            if digits:
                nid = digits.group(0)
        if nid:
            return f'{{"token":"{token_match.group(1)}"}}', f'"{nid}"'
    return None


def _session_from_values(
    rows: dict[str, str],
    *,
    browser: str,
    profile: str,
    source_path: str,
    updated_at: float,
) -> BrowserLoginSession | None:
    token_raw = (rows.get("momoToken") or "").strip()
    nid_raw = (rows.get("momoNid") or rows.get("momoOpenid") or "").strip()
    if not token_raw or not nid_raw:
        return None
    token_match = _TOKEN_VALUE.search(token_raw)
    if token_match is None:
        return None
    digits = _DIGITS_NEAR.search(nid_raw)
    if digits is None:
        return None
    return BrowserLoginSession(
        browser=browser,
        profile=profile,
        token_json=f'{{"token":"{token_match.group(1)}"}}',
        nid_json=f'"{digits.group(0)}"',
        updated_at=updated_at,
        source_path=source_path,
    )


def find_map_login_sessions(host: str = MAP_HOST) -> list[BrowserLoginSession]:
    """Return every browser profile that currently stores a myL login."""

    sessions: list[BrowserLoginSession] = []
    for profile_name, sqlite_path in _firefox_sources():
        if host not in sqlite_path.as_posix():
            continue
        rows = _sqlite_rows(sqlite_path)
        session = _session_from_values(
            rows,
            browser="Firefox",
            profile=profile_name,
            source_path=str(sqlite_path),
            updated_at=sqlite_path.stat().st_mtime,
        )
        if session is not None:
            sessions.append(session)

    for browser, profile_name, item in _chromium_sources():
        scanned = _scan_leveldb(item)
        if scanned is None:
            continue
        token_json, nid_json = scanned
        sessions.append(
            BrowserLoginSession(
                browser=browser,
                profile=profile_name,
                token_json=token_json,
                nid_json=nid_json,
                updated_at=item.stat().st_mtime,
                source_path=str(item),
            )
        )

    sessions.sort(key=lambda item: item.updated_at, reverse=True)
    return sessions


def find_newest_map_login(host: str = MAP_HOST) -> BrowserLoginSession | None:
    sessions = find_map_login_sessions(host=host)
    return sessions[0] if sessions else None
