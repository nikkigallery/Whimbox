"""自动同步并领取兑换码奖励（设置 -> 其他 -> 兑换码）"""
import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
import json
import re
import time
import urllib.error
import urllib.request

import cv2
import numpy as np

from whimbox.common.keybind import keybind
from whimbox.common.logger import logger
from whimbox.common.utils.ui_utils import skip_get_award, wait_until_appear
from whimbox.dashboard import (
    detect_account_region,
    get_redeem_wiki_cache,
    get_redeemed_codes,
    list_redeem_accounts,
    record_redeem_code,
    save_redeem_wiki_cache,
)
from whimbox.interaction.interaction_core import itt, ocr
from whimbox.task.task_template import (
    STATE_TYPE_FAILED,
    STEP_NAME_FINISH,
    TaskTemplate,
    register_step,
)
from whimbox.ui.page_assets import page_main, page_setting
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import (
    AreaRedeemCloseButton,
    AreaRedeemErrorBand,
    AreaRedeemModalPlaceholder,
    AreaRedeemModalUse,
    AreaRedeemPasteButton,
    AreaRedeemToast,
    AreaSettingOtherLeft,
    AreaSettingOtherRight,
    AreaSettingTabs,
    IconClickSkip,
    TextRedeemModalTitle,
)

BILIWIKI_REDEEM_URL = (
    "https://wiki.biligame.com/wxnn/api.php"
    "?action=parse&page=%E5%85%91%E6%8D%A2%E7%A0%81%E5%90%88%E9%9B%86&prop=wikitext&format=json"
)
GACHAFEED_OVERSEA_REDEEM_URL = "https://gachafeed.moe/zh/infinitynikki/codes/"
GAME_TIMEZONE = timezone(timedelta(hours=8))
USE_COOLDOWN_SECONDS = 3.2

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_SUBOBJECT_RE = re.compile(r"\{\{#subobject:[^|}]*\|([^}]+)\}\}")
_JSON_SCRIPT_RE = re.compile(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.S | re.I)
_CODE_TOKEN_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fff.]{3,32}$")

_COOLDOWN_RE = re.compile(r"频繁|稍后|冷却|太快|间隔|请勿重复")
_USED_RE = re.compile(r"已使用|已被使用|已兑换|已领取|使用过|领取过|兑换过|上限|同批次|同类型|重复领取")
_EXPIRED_RE = re.compile(r"过期|失效|不在有效期|已结束|不存在|无效|错误|未开启|无法使用|不正确|未激活")


def _parse_expiry(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc).astimezone(GAME_TIMEZONE)
    text = str(value).strip()
    if not text:
        return None
    m = re.fullmatch(
        r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[T\s/-]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?(.*)",
        text,
    )
    if m:
        y, mo, d, hh, mm, ss, rest = m.groups()
        date_part = f"{y}-{int(mo):02d}-{int(d):02d}"
        if hh is None:
            time_part = "23:59:59"
        else:
            sec = f":{ss}" if ss is not None else ":00"
            time_part = f"{int(hh):02d}:{mm}{sec}"
        text = f"{date_part}T{time_part}{rest.strip()}"
    else:
        text = text.replace("/", "-").replace(" ", "T")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            text += "T23:59:59+08:00"
    if not re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", text, re.IGNORECASE):
        text += "+08:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.astimezone(GAME_TIMEZONE) if dt.tzinfo else dt.replace(tzinfo=GAME_TIMEZONE)


def _platform_matches_region(platform: str, region: str) -> bool:
    p = str(platform or "").strip()
    if not p or any(token in p for token in ("全服", "通用", "全平台")):
        return True
    if region == "oversea":
        return any(token in p for token in ("国际", "海外", "外服"))
    return "国服" in p


def parse_biliwiki_entries(wikitext: str, region: str = "cn", now: datetime | None = None):
    current = (now or datetime.now(timezone.utc)).astimezone(GAME_TIMEZONE)
    entries = []
    seen = set()
    expired = set()
    for match in _SUBOBJECT_RE.finditer(str(wikitext or "")):
        fields = {}
        for part in match.group(1).split("|"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            fields[k.strip()] = v.strip()
        platform = fields.get("平台", "")
        if not _platform_matches_region(platform, region):
            continue
        code = fields.get("兑换码", "").strip()
        if not code or any(ch.isspace() for ch in code):
            continue
        expires_raw = fields.get("期限", "").strip()
        exp = _parse_expiry(expires_raw)
        key = code.lower()
        if exp is not None and exp <= current:
            expired.add(key)
            continue
        if key in seen:
            continue
        seen.add(key)
        reward = (fields.get("奖励") or fields.get("内容") or "").strip()
        entries.append({
            "code": code,
            "platform": platform or "全服",
            "expires_at": expires_raw,
            "reward": reward,
        })
    return entries, expired


def parse_biliwiki_wikitext(wikitext: str, region: str = "cn", now: datetime | None = None):
    entries, expired = parse_biliwiki_entries(wikitext, region=region, now=now)
    return [entry["code"] for entry in entries], expired


def parse_gachafeed_html(html: str, now: datetime | None = None):
    current = (now or datetime.now(timezone.utc)).astimezone(GAME_TIMEZONE)
    entries = []
    seen = set()
    expired = set()
    for match in _JSON_SCRIPT_RE.finditer(str(html or "")):
        raw_json = match.group(1).strip()
        if not raw_json.startswith("["):
            continue
        try:
            payload = json.loads(raw_json)
        except ValueError:
            continue
        if not isinstance(payload, list) or not any(
            isinstance(item, dict) and item.get("game") == "infinitynikki" and "code" in item
            for item in payload
        ):
            continue
        for item in payload:
            if not isinstance(item, dict) or item.get("game") != "infinitynikki":
                continue
            code = str(item.get("code") or "").strip()
            if not code or any(ch.isspace() for ch in code):
                continue
            key = code.lower()
            status = str(item.get("status") or "").strip().lower()
            exp = _parse_expiry(item.get("expiresAt"))
            if status != "active" or (exp is not None and exp <= current):
                expired.add(key)
                continue
            if key in seen:
                continue
            seen.add(key)
            expires_at = exp.strftime("%Y/%m/%d %H:%M:%S") if exp is not None else ""
            reward = str(item.get("rewards") or "").strip()
            entries.append({
                "code": code,
                "platform": "国际服",
                "expires_at": expires_at,
                "reward": reward,
            })
        if entries or expired:
            break
    return entries, expired


def fetch_biliwiki_entries(region: str = "cn", timeout: float = 8.0, refresh: bool = False):
    clean_region = "oversea" if str(region or "").strip().lower() == "oversea" else "cn"
    if not refresh:
        cached = get_redeem_wiki_cache(clean_region)
        if cached is not None:
            return cached

    if clean_region == "oversea":
        req = urllib.request.Request(
            GACHAFEED_OVERSEA_REDEEM_URL,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        entries, expired = parse_gachafeed_html(html)
    else:
        req = urllib.request.Request(
            BILIWIKI_REDEEM_URL,
            headers={"User-Agent": "Whimbox/1.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        wikitext = str(data.get("parse", {}).get("wikitext", {}).get("*", "") or "")
        entries, expired = parse_biliwiki_entries(wikitext, region=clean_region)

    save_redeem_wiki_cache(clean_region, entries, expired)
    return list(entries), set(expired)


def fetch_biliwiki_codes(region: str = "cn", timeout: float = 8.0, refresh: bool = False):
    entries, expired = fetch_biliwiki_entries(region=region, timeout=timeout, refresh=refresh)
    return [entry["code"] for entry in entries], expired


def list_redeem_codes_view(region: str = "auto", account: str = "", refresh: bool = False):
    accounts = list_redeem_accounts()
    selected_account = str(account or "").strip()
    if not selected_account:
        selected_account = accounts[0]["account"]

    req_region = str(region or "auto").strip().lower()
    if req_region in ("cn", "oversea"):
        resolved_region = req_region
    else:
        matched = next((a for a in accounts if a["account"] == selected_account), None)
        resolved_region = matched["region"] if matched else detect_account_region(selected_account)

    error_msg = ""
    entries = []
    try:
        entries, _ = fetch_biliwiki_entries(region=resolved_region, refresh=refresh)
    except (OSError, urllib.error.URLError, ValueError) as exc:
        error_msg = f"同步兑换码失败：{exc}"

    done = get_redeemed_codes(selected_account)
    items = []
    for entry in entries:
        status = done.get(entry["code"].lower(), "pending")
        items.append({
            **entry,
            "status": status,
            "claimed": status in ("redeemed", "already_used"),
        })

    return {
        "region": resolved_region,
        "account": selected_account,
        "accounts": accounts,
        "items": items,
        "error": error_msg,
    }


def parse_extra_codes(raw: str):
    tokens = re.split(r"[,，;；\s]+", str(raw or "").strip())
    result = []
    for tok in tokens:
        cleaned = tok.strip().strip("「」『』【】\"'`<>()")
        if (
            cleaned
            and _CODE_TOKEN_RE.fullmatch(cleaned)
            and not re.fullmatch(r"[\d.]+", cleaned)
            and not re.search(r"(?<!\d)\.|\.(?!\d)", cleaned)
        ):
            result.append(cleaned)
    return result


def collect_candidate_codes(region: str = "cn", extra_codes: str = "", log=None):
    known_expired = set()
    auto_codes = []
    try:
        active, expired = fetch_biliwiki_codes(region=region)
        known_expired.update(expired)
        auto_codes.extend(active)
    except (OSError, urllib.error.URLError, ValueError) as exc:
        if log:
            log(f"在线兑换码同步失败（{exc}），继续检查手动兑换码")

    ordered = []
    seen = set()
    for code in auto_codes:
        key = code.lower()
        if key in seen or key in known_expired:
            continue
        seen.add(key)
        ordered.append((code, False))
    for code in parse_extra_codes(extra_codes):
        key = code.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append((code, True))
    return ordered


def _classify_hint(text: str):
    clean = "".join(str(text or "").split())
    if not clean:
        return None
    if _COOLDOWN_RE.search(clean):
        return "cooldown"
    if _USED_RE.search(clean):
        return "already_used"
    if _EXPIRED_RE.search(clean):
        return "expired"
    return None


def _setup_win32_clipboard():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    return user32, kernel32


def _open_clipboard(user32) -> bool:
    for _ in range(5):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def get_clipboard_text():
    try:
        user32, kernel32 = _setup_win32_clipboard()
        if not _open_clipboard(user32):
            return False, ""
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return False, ""
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return False, ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return False, ""
            try:
                return True, ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        return False, ""


def set_clipboard_text(text: str) -> bool:
    try:
        user32, kernel32 = _setup_win32_clipboard()
        if not _open_clipboard(user32):
            return False
        handle = None
        try:
            if not user32.EmptyClipboard():
                return False
            raw = (str(text) + "\x00").encode("utf-16-le")
            handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(raw))
            if not handle:
                return False
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return False
            try:
                ctypes.memmove(ptr, raw, len(raw))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(_CF_UNICODETEXT, handle):
                return False
            handle = None  # Ownership transferred to the clipboard.
            return True
        finally:
            if handle:
                kernel32.GlobalFree(handle)
            user32.CloseClipboard()
    except Exception:
        return False


class RedeemCodesTask(TaskTemplate):
    def __init__(self, session_id, account=None, region=None, extra_codes=""):
        super().__init__(session_id=session_id, name="redeem_codes_task")
        self.account = str(account or "").strip()
        self.region = str(region or "").strip().lower()
        self.extra_codes = str(extra_codes or "").strip()
        self.pending_codes = []
        self.last_use_at = 0.0

    def _detect_hud_uid(self):
        try:
            frame = itt.capture()
            if frame is None or not frame.size:
                return ""
            roi = cv2.resize(frame[-45:, :260], None, fx=2, fy=2)
            text = ocr.get_all_texts(roi, mode=1)
            match = re.search(r"UID[:：]?([1-9][0-9]{8})", "".join(text.split()), re.I)
            return match[1] if match else ""
        except Exception:
            return ""

    def _resolve_account_and_region(self):
        uid = self.account if re.fullmatch(r"[1-9][0-9]{8}", self.account) else self._detect_hud_uid()
        if not self.account:
            self.account = uid or "local:default"
        if self.region not in ("cn", "oversea"):
            self.region = detect_account_region(uid or self.account)

    def _other_ready(self) -> bool:
        left_dict = itt.ocr_and_detect_posi(AreaSettingOtherLeft)
        return "兑换码" in left_dict

    def _modal_ready(self) -> bool:
        return itt.get_text_existence(TextRedeemModalTitle)

    def _modal_has_placeholder(self) -> bool:
        text = itt.ocr_single_line(AreaRedeemModalPlaceholder)
        return "输入兑换码" in text

    def _switch_to_other_tab(self) -> bool:
        if self._other_ready():
            return True
        tabs = itt.ocr_and_detect_posi(AreaSettingTabs)
        if "其他" in tabs:
            AreaSettingTabs.click(target_box=tabs["其他"])
            itt.delay(0.5)
            if self._other_ready():
                return True
        elif "功能" in tabs:
            AreaSettingTabs.click(target_box=tabs["功能"])
            itt.delay(0.4)
            tabs = itt.ocr_and_detect_posi(AreaSettingTabs)
            if "其他" in tabs:
                AreaSettingTabs.click(target_box=tabs["其他"])
                itt.delay(0.5)
                if self._other_ready():
                    return True
        for _ in range(6):
            if self.need_stop():
                return False
            if self._other_ready():
                return True
            itt.key_press("e")
            itt.delay(0.35)
        return self._other_ready()

    def _click_open_modal(self) -> bool:
        left_dict = itt.ocr_and_detect_posi(AreaSettingOtherLeft)
        row_box = left_dict.get("兑换码")
        if not row_box:
            return False
        row_cy = (row_box[1] + row_box[3]) / 2
        right_dict = itt.ocr_and_detect_posi(AreaSettingOtherRight)
        target_box = None
        for text, box in right_dict.items():
            if "使用" not in text:
                continue
            btn_cy = (box[1] + box[3]) / 2
            if abs(btn_cy - row_cy) <= 42:
                target_box = box
                break
        if target_box is None:
            return False
        AreaSettingOtherRight.click(target_box=target_box)
        itt.delay(0.5)
        return self._modal_ready()

    def _reset_modal_if_dirty(self) -> bool:
        if not self._modal_ready():
            if not self._switch_to_other_tab():
                return False
            return self._click_open_modal()
        if self._modal_has_placeholder():
            return True
        AreaRedeemCloseButton.click()
        itt.delay(0.4)
        return self._click_open_modal()

    def _fill_code(self, code: str) -> bool:
        if not set_clipboard_text(code):
            return False
        AreaRedeemPasteButton.click()
        itt.delay(0.3)
        return not self._modal_has_placeholder()

    def _dismiss_reward_to_modal(self) -> bool:
        if not skip_get_award():
            return False
        for _ in range(3):
            if self.need_stop():
                return False
            if self._modal_ready():
                return True
            if wait_until_appear(IconClickSkip, retry_time=1):
                itt.delay(0.4)
                itt.key_press(keybind.KEYBIND_INTERACTION)
        return self._modal_ready()

    def _poll_submit_outcome(self):
        deadline = time.monotonic() + 4.5
        saw_red_band = False
        last_hint = ""
        poll_idx = 0
        while not self.need_stop() and time.monotonic() < deadline:
            if wait_until_appear(IconClickSkip, retry_time=1):
                if not self._dismiss_reward_to_modal():
                    return "error", "领取奖励后未能返回兑换弹窗"
                return "redeemed", ""

            band_cap = itt.capture(anchor_posi=AreaRedeemErrorBand.position)
            if band_cap is not None and band_cap.size:
                hsv = cv2.cvtColor(band_cap, cv2.COLOR_BGR2HSV)
                red_mask = cv2.inRange(hsv, (0, 80, 90), (14, 255, 255)) | cv2.inRange(
                    hsv, (165, 80, 90), (180, 255, 255)
                )
                if cv2.countNonZero(red_mask) >= 18:
                    saw_red_band = True
                    band_text = itt.ocr_single_line(AreaRedeemErrorBand)
                    if band_text:
                        last_hint = band_text
                        kind = _classify_hint(band_text)
                        if kind is not None:
                            return kind, band_text

            if poll_idx % 2 == 1:
                toast_text = itt.ocr_single_line(AreaRedeemToast)
                if toast_text:
                    last_hint = toast_text
                    kind = _classify_hint(toast_text)
                    if kind is not None:
                        return kind, toast_text

            if saw_red_band and time.monotonic() - self.last_use_at >= 1.6:
                return "expired", last_hint or "检测到红色失效提示"

            poll_idx += 1
            time.sleep(0.12)
        return "unknown", last_hint

    def _redeem_one(self, code: str):
        for attempt in range(2):
            if self.need_stop():
                return "error", "任务已停止"
            if not self._reset_modal_if_dirty():
                return "error", "兑换弹窗未就绪"
            if not self._fill_code(code):
                return "error", "未能填入兑换码"
            if self.last_use_at > 0.0:
                remaining = USE_COOLDOWN_SECONDS - (time.monotonic() - self.last_use_at)
                if remaining > 0.0:
                    time.sleep(remaining)
            use_dict = itt.ocr_and_detect_posi(AreaRedeemModalUse)
            use_box = use_dict.get("使用")
            if use_box:
                AreaRedeemModalUse.click(target_box=use_box)
            else:
                AreaRedeemModalUse.click()
            self.last_use_at = time.monotonic()
            outcome, detail = self._poll_submit_outcome()
            if outcome == "cooldown" and attempt == 0:
                self.log_to_gui(f"兑换码「{code}」触发使用冷却，等待后重试")
                time.sleep(USE_COOLDOWN_SECONDS)
                continue
            return outcome, detail
        return "error", "超过重试次数"

    @register_step("同步兑换码")
    def step1(self):
        self._resolve_account_and_region()
        region_label = "国际服" if self.region == "oversea" else "国服"
        candidates = collect_candidate_codes(
            region=self.region,
            extra_codes=self.extra_codes,
            log=self.log_to_gui,
        )
        done = get_redeemed_codes(self.account)
        self.pending_codes = []
        for code, is_manual in candidates:
            prev = done.get(code.lower())
            if prev in ("redeemed", "already_used"):
                continue
            if not is_manual and prev == "expired":
                continue
            self.pending_codes.append(code)

        if not self.pending_codes:
            self.update_task_result(message=f"暂无待兑换的新兑换码（{region_label}）")
            return STEP_NAME_FINISH
        self.log_to_gui(f"发现 {len(self.pending_codes)} 个待尝试兑换码（{region_label}）")

    @register_step("打开兑换码弹窗")
    def step2(self):
        ui_control.goto_page(page_setting)
        itt.wait_until_stable(threshold=0.97)
        if not self._switch_to_other_tab():
            self.update_task_result(status=STATE_TYPE_FAILED, message="未能切换到设置的「其他」页")
            return "step4"
        if not self._click_open_modal():
            self.update_task_result(status=STATE_TYPE_FAILED, message="未能打开兑换奖励弹窗")
            return "step4"

    @register_step("依次兑换")
    def step3(self):
        had_text, saved_clip = get_clipboard_text()
        redeemed_count = 0
        try:
            for code in self.pending_codes:
                if self.need_stop():
                    return
                outcome, detail = self._redeem_one(code)
                if outcome == "redeemed":
                    record_redeem_code(self.account, code, "redeemed")
                    redeemed_count += 1
                    self.log_to_gui(f"兑换码「{code}」兑换成功")
                elif outcome == "already_used":
                    record_redeem_code(self.account, code, "already_used", detail=detail)
                    self.log_to_gui(f"兑换码「{code}」已使用，已记录跳过")
                elif outcome == "expired":
                    record_redeem_code(self.account, code, "expired", detail=detail)
                    self.log_to_gui(f"兑换码「{code}」已过期或无效，已记录跳过")
                elif outcome == "unknown":
                    self.log_to_gui(f"兑换码「{code}」未检测到结果提示，跳过继续")
                else:
                    self.update_task_result(status=STATE_TYPE_FAILED, message=detail or f"兑换「{code}」失败")
                    return
        finally:
            if had_text:
                set_clipboard_text(saved_clip)
            if self._modal_ready():
                AreaRedeemCloseButton.click()
                itt.delay(0.3)

        region_label = "国际服" if self.region == "oversea" else "国服"
        if redeemed_count > 0:
            self.update_task_result(message=f"成功兑换 {redeemed_count} 个兑换码（{region_label}）")
        else:
            self.update_task_result(message=f"待尝试兑换码均已使用或失效（{region_label}）")

    @register_step("退出设置页面")
    def step4(self):
        ui_control.goto_page(page_main)


if __name__ == "__main__":
    task = RedeemCodesTask(session_id="debug")
    result = task.task_run()
    print(result.to_dict())
