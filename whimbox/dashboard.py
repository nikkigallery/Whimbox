"""Local dashboard: only summary fields, never journal credentials or task logs."""
import json
import re
import threading
import time
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path


@contextmanager
def _database():
    from whimbox.common.path_lib import CONFIG_PATH
    with closing(sqlite3.connect(Path(CONFIG_PATH) / "dashboard.sqlite3", timeout=5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS roles(uid TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS login_uids(login TEXT PRIMARY KEY, uid TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS completed(day TEXT, account TEXT, label TEXT,
                   PRIMARY KEY(day,account,label))""")
        db.execute("CREATE TABLE IF NOT EXISTS sparkle_details(uid TEXT PRIMARY KEY, suits TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS failed_steps(day TEXT, account TEXT, label TEXT,
                   PRIMARY KEY(day,account,label))""")
        db.execute("""CREATE TABLE IF NOT EXISTS failed_reasons(day TEXT, account TEXT, label TEXT,
                   reason TEXT NOT NULL DEFAULT '',
                   PRIMARY KEY(day,account,label))""")
        db.execute("""CREATE TABLE IF NOT EXISTS step_order(seq INTEGER PRIMARY KEY AUTOINCREMENT,
                   day TEXT, account TEXT, label TEXT,
                   UNIQUE(day,account,label))""")
        db.execute("""CREATE TABLE IF NOT EXISTS path_runs(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   day TEXT NOT NULL,
                   path_name TEXT NOT NULL,
                   status TEXT NOT NULL,
                   message TEXT NOT NULL DEFAULT '',
                   finished_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS redeem_codes(
                   account TEXT NOT NULL,
                   code TEXT NOT NULL,
                   status TEXT NOT NULL,
                   detail TEXT NOT NULL DEFAULT '',
                   updated_at TEXT NOT NULL,
                   PRIMARY KEY(account, code))""")
        db.execute("""CREATE TABLE IF NOT EXISTS redeem_wiki_cache(
                   region TEXT PRIMARY KEY,
                   day TEXT NOT NULL,
                   entries TEXT NOT NULL,
                   expired TEXT NOT NULL,
                   updated_at TEXT NOT NULL)""")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            _repair_ocr_uid_suffixes(db)
            db.execute("PRAGMA user_version = 1")
        yield db


def _repair_ocr_uid_suffixes(db):
    # Only the old HUD reader's 10–11 digit keys, never journal UIDs or local: logins.
    extra_digits = "length({0}) IN (10,11) AND {0} GLOB '[1-9]*' AND {0} NOT GLOB '*[^0-9]*'"
    for table in ("completed", "failed_steps"):
        where = extra_digits.format("account")
        db.execute(f"""INSERT OR IGNORE INTO {table}(day,account,label)
                       SELECT day,substr(account,1,9),label FROM {table} WHERE {where}""")
        db.execute(f"DELETE FROM {table} WHERE {where}")
    where = extra_digits.format("account")
    db.execute(f"""INSERT OR IGNORE INTO failed_reasons(day,account,label,reason)
                   SELECT day,substr(account,1,9),label,reason FROM failed_reasons WHERE {where}""")
    db.execute(f"DELETE FROM failed_reasons WHERE {where}")
    db.execute(f"""INSERT OR IGNORE INTO step_order(day,account,label)
                   SELECT day,substr(account,1,9),label FROM step_order WHERE {where} ORDER BY seq""")
    db.execute(f"DELETE FROM step_order WHERE {where}")
    db.execute("UPDATE login_uids SET uid=substr(uid,1,9) WHERE " + extra_digits.format("uid"))


def resolve_game_account(login, uid=None):
    """Bind a selector login to an observed HUD UID; NULL marks an ambiguous login."""
    pending = "local:" + (login or "未识别账号")
    if not login or login == "未识别账号":
        return uid or pending
    with _database() as db:
        row = db.execute("SELECT uid FROM login_uids WHERE login=?", (login,)).fetchone()
        if not uid:
            return (row and row[0]) or pending
        if row and row[0] != uid:
            # Masked login names can collide. Never move previously attributed UID history.
            db.execute("UPDATE login_uids SET uid=NULL WHERE login=?", (login,))
            return uid
        db.execute("INSERT OR IGNORE INTO login_uids VALUES (?,?)", (login, uid))
        for table in ("completed", "failed_steps"):
            db.execute(f"""INSERT OR IGNORE INTO {table}(day,account,label)
                           SELECT day,?,label FROM {table} WHERE account=?""", (uid, pending))
            db.execute(f"DELETE FROM {table} WHERE account=?", (pending,))
        db.execute("""INSERT OR IGNORE INTO failed_reasons(day,account,label,reason)
                      SELECT day,?,label,reason FROM failed_reasons WHERE account=?""", (uid, pending))
        db.execute("DELETE FROM failed_reasons WHERE account=?", (pending,))
        db.execute("""INSERT OR IGNORE INTO step_order(day,account,label)
                      SELECT day,?,label FROM step_order WHERE account=? ORDER BY seq""", (uid, pending))
        db.execute("DELETE FROM step_order WHERE account=?", (pending,))
    return uid


def completed(account, label):
    today = date.today().isoformat()
    with _database() as db:
        db.execute("INSERT OR IGNORE INTO step_order(day,account,label) VALUES (?,?,?)",
                   (today, account, label))
        db.execute("DELETE FROM failed_reasons WHERE day=? AND account=? AND label=?",
                   (today, account, label))
        return db.execute("INSERT OR IGNORE INTO completed VALUES (?,?,?)",
                   (today, account, label)).rowcount == 1


def record_step(account, label, status, reason=""):
    if status == "success":
        return completed(account, label)
    if status != "failed":
        return False  # Disabled, skipped and interrupted steps are not completed attempts.
    today = date.today().isoformat()
    clean_reason = str(reason or "").strip()[:300]
    with _database() as db:
        db.execute("INSERT OR IGNORE INTO step_order(day,account,label) VALUES (?,?,?)",
                   (today, account, label))
        inserted = db.execute("INSERT OR IGNORE INTO failed_steps VALUES (?,?,?)",
                              (today, account, label)).rowcount == 1
        reason_updated = False
        if clean_reason:
            prev = db.execute(
                "SELECT reason FROM failed_reasons WHERE day=? AND account=? AND label=?",
                (today, account, label),
            ).fetchone()
            if not prev or prev[0] != clean_reason:
                db.execute(
                    "INSERT OR REPLACE INTO failed_reasons VALUES (?,?,?,?)",
                    (today, account, label, clean_reason),
                )
                reason_updated = True
        return inserted or reason_updated


def record_path_run(path_name, status, message=""):
    today = date.today().isoformat()
    finished_at = datetime.now().astimezone().strftime("%H:%M:%S")
    clean_name = str(path_name or "").strip()[:120] or "未命名路线"
    clean_status = status if status in {"success", "failed", "stopped"} else "failed"
    clean_message = str(message or "").strip()[:300]
    with _database() as db:
        db.execute(
            "INSERT INTO path_runs(day, path_name, status, message, finished_at) VALUES (?,?,?,?,?)",
            (today, clean_name, clean_status, clean_message, finished_at),
        )
    return True


def detect_account_region(uid=None):
    """根据看板已记录的角色信息区分国服(cn)与国际服(oversea)。"""
    clean_uid = str(uid or "").strip()
    if clean_uid.startswith("oversea:"):
        return "oversea"
    with _database() as db:
        rows = [r[0] for r in db.execute("SELECT uid FROM roles").fetchall() if r and r[0]]
    if clean_uid:
        if f"oversea:{clean_uid}" in rows:
            return "oversea"
        if clean_uid in rows:
            return "cn"
    if rows:
        has_oversea = any(r.startswith("oversea:") for r in rows)
        has_cn = any(not r.startswith("oversea:") for r in rows)
        if has_oversea and not has_cn:
            return "oversea"
        if has_cn:
            return "cn"
    from whimbox.config.config import global_config
    region = str(global_config.get("MapMask", "pearpal_region", "cn") or "cn").strip().lower()
    return "oversea" if region == "oversea" else "cn"


def get_redeemed_codes(account):
    clean_account = str(account or "").strip()
    if not clean_account:
        return {}
    with _database() as db:
        rows = db.execute(
            "SELECT code, status FROM redeem_codes WHERE account=?",
            (clean_account,),
        ).fetchall()
    return {str(code).lower(): str(status) for code, status in rows}


def record_redeem_code(account, code, status, detail=""):
    clean_account = str(account or "").strip()
    clean_code = str(code or "").strip().lower()
    if not clean_account or not clean_code:
        return False
    updated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    clean_detail = str(detail or "").strip()[:200]
    with _database() as db:
        db.execute(
            "INSERT OR REPLACE INTO redeem_codes(account, code, status, detail, updated_at) VALUES (?,?,?,?,?)",
            (clean_account, clean_code, str(status), clean_detail, updated_at),
        )
    return True


def list_redeem_accounts():
    accounts = []
    seen = set()
    with _database() as db:
        role_rows = db.execute("SELECT uid, snapshot FROM roles ORDER BY uid").fetchall()
        code_rows = db.execute("SELECT DISTINCT account FROM redeem_codes ORDER BY account").fetchall()

    for raw_uid, raw_snapshot in role_rows:
        uid_key = str(raw_uid or "").strip()
        if not uid_key:
            continue
        region = "oversea" if uid_key.startswith("oversea:") else "cn"
        account = uid_key.split("oversea:", 1)[1] if region == "oversea" else uid_key
        if not account or account in seen:
            continue
        seen.add(account)
        name = ""
        try:
            snap = json.loads(raw_snapshot or "{}")
            name = str(snap.get("name") or "").strip()
        except Exception:
            name = ""
        label = f"{name} ({account})" if name else account
        accounts.append({"account": account, "label": label, "region": region})

    for (raw_acc,) in code_rows:
        account = str(raw_acc or "").strip()
        if not account or account in seen:
            continue
        seen.add(account)
        accounts.append({
            "account": account,
            "label": "默认账号" if account == "local:default" else account,
            "region": detect_account_region(account),
        })

    if not accounts:
        accounts.append({
            "account": "local:default",
            "label": "默认账号",
            "region": detect_account_region(),
        })
    return accounts


def set_redeem_code_claimed(account, code, claimed: bool):
    clean_account = str(account or "").strip()
    clean_code = str(code or "").strip().lower()
    if not clean_account or not clean_code:
        return False
    if claimed:
        return record_redeem_code(clean_account, clean_code, "redeemed", detail="手动标记已领取")
    with _database() as db:
        db.execute(
            "DELETE FROM redeem_codes WHERE account=? AND code=?",
            (clean_account, clean_code),
        )
    return True


def get_redeem_wiki_cache(region, day=None):
    clean_region = "oversea" if str(region or "").strip().lower() == "oversea" else "cn"
    target_day = str(day or date.today().isoformat())
    with _database() as db:
        row = db.execute(
            "SELECT day, entries, expired FROM redeem_wiki_cache WHERE region=?",
            (clean_region,),
        ).fetchone()
    if not row or row[0] != target_day:
        return None
    try:
        entries = json.loads(row[1] or "[]")
        expired = set(json.loads(row[2] or "[]"))
        if isinstance(entries, list):
            return entries, expired
    except Exception:
        return None
    return None


def save_redeem_wiki_cache(region, entries, expired, day=None):
    clean_region = "oversea" if str(region or "").strip().lower() == "oversea" else "cn"
    target_day = str(day or date.today().isoformat())
    updated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    with _database() as db:
        db.execute(
            "INSERT OR REPLACE INTO redeem_wiki_cache(region, day, entries, expired, updated_at) VALUES (?,?,?,?,?)",
            (
                clean_region,
                target_day,
                json.dumps(list(entries), ensure_ascii=False),
                json.dumps(sorted(set(expired)), ensure_ascii=False),
                updated_at,
            ),
        )
    return True


# Recognized dispatch materials in the CN journal (schedule module 5766).
_DIG_MATERIALS = frozenset("""
风铃子 花球娘 尖帽仙 美甲金龟 兔尾绒团 瓜子珠 兔兔妆粉 草绒球 滋滋花粉 飞球果 满满果 风絮草
画帽羽毛 花环毛团 兜帽绒羽 明珠翎羽 礅礅毛团 羽毛笔鱼 厨师帽鱼 胡子鲶鱼 手绢鱼 插梳鱼 织衣蛛 美食家蜜蜂
芭蕾豆娘 泳镜蝽 发卡蚱蜢 刺绣蛾 珠链蝶 耳坠萤 汪汪毛线 骑士马鬃 衬衫毛团 蓝珀鸟羽 花香羊毛 布布果
纽扣松果 珠花贝壳 小星扇贝 小绵菊 壁灯红椒 路灯花 领结毛团 抱抱绒团 名流鸦羽 发夹泥鳅 笔刷鱼 蝴蝶结鱼
大笔刷鱼 噼啪花粉 玉簪蚱蜢 画眉毛团 胭脂芙蕖 荷包草 雾绡鱼 云尾锦鲤 纯真丝线 闪光粒子 心碎补丁 凶猛鲨布
缠绕丝带 振翅布块 顽固皮革 回避纽扣 纠结补丁 刁钻补丁 空洞绳结 坚硬碎布 严肃皮带 激进革布 莽撞铁扣 怒火绶带
痴妄纽扣 怅然珠串 竹刃布片 枫矢布片 花盾布片 墨晕铁扣 彷徨绳结 尘封画轴 木夹跳甲 裁衣甲 板刷狸绒 扣扣毛球
行鹭羽 绒领毛团 结结蕨 垂穗魔果 针蕊水仙 恋恋左心鱼 恋恋右心鱼 晕妆鱼 裁尺鱼 星绸鱼 蜜妆粉 巨兽鬃绒
巨兽掌绒 巨兽背绒 蜜妆兔绒 盗面毛团 草裙毛团 咕咕之羽 小野菊 沙沙毛团 探险家蜜蜂 发圈蛞蝓 珠贝花 枯叶缝片
急躁布片 贪婪花布 傲慢织片 迷惘绳结 缠乱麻绳 诡诈布片 破碎陶片 惊惧鲨布 顽劣鲨布 沉沦麻缕 躁动皮革 焦枯布块
图纹饰块 风旋果 羽巾绒 金灵毛球 汐荧蟹 晴雨伞 龙棘瑚 蓝鳞晶 革袋甲 珍蛛 埙音甲 乖僻帛片
孤灯绳缕 惊惧绳结 喧嚣布带 嗔怨铜片 枯朽布片 偏执织片 逃避缝片 狠厉布块 怨恨绳结 阴鸷绳结 诡面鲨布 纹面鲨布
火爆绳结 重铸布块 执拗花布 仰天鲨布 莽躁鲨布 固守饰块 铁剑鱼 机雀羽 桂冠翎羽 机芯果 蓝玉甲虫 金轴蜻蜓
斗篷绒毛 宝钻飞鱼 石眼圣歌鱼 鎏砂石 瑰心石 映夜石 绿祷石 吐司毛团 礼服毛团 卷耳绒团 夜爵绒毛 雾妆兔绒
晨暮尾羽 船长鸥羽 星月毛团 鸭獭绒团 莹贝好运星 克罗玛玫瑰 蕾纱鸢尾 晴露蜜伞 酸金香柠 揉纱鸢尾 未坠之露 花绘蟹
漆星瓢虫 闪闪袋虫 漆彩瓢虫 圆号庆典天牛 小号庆典天牛 长号庆典天牛 采金娘 花曲天牛 花腹蝽 收集者布片 画家织片 创作者缝片
作家皮革 求知者残布 童趣丝线 永囚之画
""".split())
_DIG_HOURS = {1: 4, 2: 8, 3: 12, 4: 20}


def _daily_display(snapshot, now):
    """Project the stored sample for display; never overwrite its baseline."""
    result = dict(snapshot)
    stamp, energy = snapshot.get("asOf"), snapshot.get("energy")
    if stamp and energy is not None:
        result["energy"] = 350 if stamp > now else min(350, energy + (now - stamp) // 300)
    # CN journal compares against 04:00 on the server's current calendar date.
    reset = (now + 8 * 3600) // 86400 * 86400 - 4 * 3600
    if not snapshot.get("wishTimezone") and stamp and stamp < reset <= now and snapshot.get("wishes") is not None:
        result["wishes"] = 0
    finishes = snapshot.get("digFinishes")
    if finishes is not None:
        result["digStatus"] = ("暂无挖掘" if not finishes else "努力挖掘中！"
                               if any(t is not None and now < t for t in finishes) else
                               "挖掘已完成" if all(t is not None for t in finishes) else "")
    return result


# Older versions recorded these setup actions as daily tasks.
_LEGACY_ABILITY_STEPS = {"开启常驻能力", "开启化万相", "开启幸福雪未融"}


def overview():
    today = date.today().isoformat()
    with _database() as db:
        now = int(time.time())
        roles = [_daily_display(json.loads(s), now) for s, in db.execute("SELECT snapshot FROM roles ORDER BY uid")]
        history = {}
        for account, label in db.execute("SELECT account,label FROM completed WHERE day=? ORDER BY rowid", (today,)):
            if label not in _LEGACY_ABILITY_STEPS:
                history.setdefault(account, []).append(label)
        failed = {}
        failed_reasons = {}
        for account, label, reason in db.execute("""SELECT f.account, f.label, COALESCE(r.reason, '')
                FROM failed_steps f
                LEFT JOIN failed_reasons r
                  ON r.day=f.day AND r.account=f.account AND r.label=f.label
                WHERE f.day=?
                  AND NOT EXISTS (SELECT 1 FROM completed c WHERE c.day=f.day AND c.account=f.account AND c.label=f.label)
                ORDER BY f.rowid""", (today,)):
            if label not in _LEGACY_ABILITY_STEPS:
                failed.setdefault(account, []).append(label)
                if reason:
                    failed_reasons.setdefault(account, {})[label] = reason
        step_order = {}
        for account, label in db.execute(
            "SELECT account, label FROM step_order WHERE day=? ORDER BY seq",
            (today,),
        ):
            if label not in _LEGACY_ABILITY_STEPS:
                step_order.setdefault(account, []).append(label)
        path_runs = [
            {
                "id": row[0],
                "path_name": row[1],
                "status": row[2],
                "message": row[3],
                "finished_at": row[4],
            }
            for row in db.execute(
                "SELECT id, path_name, status, message, finished_at FROM path_runs WHERE day=? ORDER BY id DESC",
                (today,),
            )
        ]
    return {
        "day": today,
        "roles": roles,
        "completed": history,
        "failed": failed,
        "failed_reasons": failed_reasons,
        "step_order": step_order,
        "path_runs": path_runs,
    }


def journal_snapshot(payload, role):
    gm, own = payload.get("info_from_gm"), payload.get("info_from_self")
    if payload.get("flag") != 0 or not isinstance(gm, dict) or not isinstance(own, dict):
        raise ValueError("请在美鸭梨手账中同步游戏数据，再试一次")
    uid = str(gm.get("role_id") or "")
    if not re.fullmatch(r"[1-9]\d{5,11}", uid):
        raise ValueError("手账未返回有效的搭配师编号")
    def number(v):
        if isinstance(v, str) and re.fullmatch(r"[0-9]{1,12}", v):
            v = int(v)
        return v if type(v) is int and v >= 0 else None
    slots = gm.get("dispatch")
    finishes = None
    if isinstance(slots, list):
        finishes = []
        for slot in slots[:4]:
            if not isinstance(slot, dict) or not isinstance(slot.get("text"), str) or slot["text"] not in _DIG_MATERIALS:
                continue
            start, hours = number(slot.get("start_time")), _DIG_HOURS.get(number(slot.get("spend_time")))
            finishes.append(start + 3600 * hours if start is not None and hours else None)
    balls = own.get("magic_ball_list")
    variants = {(str(i["magic_ball_id"]), str(i["magic_ball_color"])) for i in balls
                if isinstance(i, dict) and i.get("magic_ball_id") is not None
                and i.get("magic_ball_color") is not None} if isinstance(balls, list) else None
    role = role if isinstance(role, dict) and str(role.get("uid") or role.get("role_id") or uid) == uid else {}
    name = role.get("nickname") or role.get("role_name")
    avatar = role.get("avatar")
    if isinstance(avatar, str) and avatar.startswith("//"):
        avatar = "https:" + avatar
    return {"uid": uid, "name": str(name or gm.get("role_name") or uid)[:80],
            "avatar": avatar if isinstance(avatar, str) and avatar.startswith("https://") else None,
            "dig": len(finishes) if finishes is not None else None, "digFinishes": finishes,
            "clothes": number(gm.get("cloth_num", own.get("cloth_num"))),
            "sparkles": len(variants) if variants is not None else None,
            "energy": number(gm.get("energy")), "wishes": number(gm.get("daily_task")),
            "asOf": number(gm.get("timestamp")), "synced": datetime.now().astimezone().isoformat(timespec="seconds")}


def sparkle_details(uid):
    with _database() as db:
        row = db.execute("SELECT suits FROM sparkle_details WHERE uid=?", (uid,)).fetchone()
    return json.loads(row[0]) if row else []


def forget_role(uid):
    with _database() as db:
        db.execute("DELETE FROM roles WHERE uid=?", (uid,))
        db.execute("DELETE FROM sparkle_details WHERE uid=?", (uid,))
    return True  # Daily completion history is independent of journal login.


def suit_matrix(catalog, owned):
    acquired = {(str(b.get("magic_ball_id")), str(b.get("magic_ball_color"))) for b in owned if isinstance(b, dict)}
    colors = {str(c["flag"]): c["color_type"] for c in catalog["magic_ball_color_list"]}
    items = {}
    for item in catalog["magic_ball_item_list"]:
        items.setdefault(str(item["suit_flag"]), []).append(item)
    result = []
    for suit in sorted(catalog["magic_ball_suit_list"], key=lambda s: s.get("updated_at") or "", reverse=True):
        sid = str(suit["flag"])
        rows = {}
        for item in sorted(items.get(sid, []), key=lambda i: int(i["position_type"])):
            part = int(item["position_type"]) - 1
            if part not in range(3):
                continue
            for icon in item.get("color_icons") or []:
                flag = str(icon["flag"])
                color = colors.get(flag)
                if color:
                    rows.setdefault(color, [None]*3)[part] = {
                        "icon": icon.get("url"), "owned": (str(item["flag"]), flag) in acquired}
        if rows:
            name = suit.get("name")
            if isinstance(name, list):
                name = next((n.get("text") for n in name if n.get("lang") == "zh-cn"), None)
            result.append({"id": sid, "name": name or sid, "rows": [
                {"color": c, "parts": rows[c]} for c in sorted(rows, key=lambda c: c == "彩色")]})
    return result


_catalog_lock = threading.Lock()
_catalog = {}


def _sparkle_catalog(region):
    import requests
    with _catalog_lock:
        cached = _catalog.get(region.name)
        if cached and time.monotonic() - cached[0] < 86400:
            return cached[1]
        res = requests.post(region.api_base + "/v1/strategy/main/suit/list",
                            json={"client_id": region.client_id}, timeout=(5, 15))
        res.raise_for_status()
        data = res.json()["data"]
        if not all(isinstance(data.get(k), list) and data[k] for k in
                   ("magic_ball_suit_list", "magic_ball_item_list", "magic_ball_color_list")):
            raise ValueError("闪光目录不可用")
        catalog = {k: data[k] for k in ("magic_ball_suit_list", "magic_ball_item_list", "magic_ball_color_list")}
        _catalog[region.name] = time.monotonic(), catalog
        return catalog


class JournalAuthExpired(ValueError):
    rpc_reason = "journal_auth_expired"

    def __init__(self):
        super().__init__("登录已过期，请重新登录")


class JournalUnavailable(ValueError):
    rpc_reason = "journal_unavailable"

    def __init__(self):
        super().__init__("暂时无法获取最新手账数据，请稍后重试")


def _check_journal_status(data, region, path):
    from loguru import logger
    code = data.get("code")
    if code in (None, 0, "0"):
        return
    msg = str(data.get("info") or data.get("msg") or data.get("message") or "").lower()
    auth = any(word in msg for word in ("登录", "登陆", "身份", "认证", "鉴权", "token", "auth", "openid"))
    invalid = any(word in msg for word in ("过期", "无效", "失效", "失败", "错误", "invalid", "expired", "unauthorized", "fail"))
    # CN note/book/info returns HTTP 200, {"code":1801,"info":"need login."}
    # when there is no valid journal login.
    expired = (str(code) == "401" or
               (region == "cn" and path == "note/book/info" and str(code) == "1801") or (auth and invalid) or
               any(word in msg for word in ("未登录", "未登陆", "请先登录", "请重新登录",
                                             "not logged", "unauthorized", "login required", "need login")))
    # Log only a bounded numeric code and a fixed category, never upstream free text.
    safe_code = str(code) if type(code) in (str, int) and re.fullmatch(r"-?[0-9]{1,8}", str(code)) else "unknown"
    reason = ("auth" if expired else "rate_limit" if any(s in msg for s in ("频繁", "限流", "too many"))
              else "busy" if any(s in msg for s in ("繁忙", "busy")) else "other")
    logger.warning("美鸭梨手账 {} {}: stage=api code={} reason={}", region, path, safe_code, reason)
    if expired:
        raise JournalAuthExpired()
    raise JournalUnavailable()


def sync_journal(token, nid, expected_uid=None, region="cn"):
    import requests
    from loguru import logger
    from whimbox.map.mask.pearpal_auth import parse_login_storage
    from whimbox.map.mask.pearpal_debug import decode_snappy_json, PearPalDebugError
    from whimbox.map.mask.pearpal_regions import get_pearpal_region
    config = get_pearpal_region(region)
    creds = parse_login_storage(token, nid)
    body = {"client_id": config.client_id, "token": creds.token, "openid": creds.openid}
    base = config.api_base + "/v1/strategy/user/"
    def fetch(path):
        with requests.post(base + path, json=body, timeout=(5, 15),
                           allow_redirects=False, stream=True) as response:
            if response.status_code == 401:
                raise JournalAuthExpired()
            if response.status_code != 200:
                logger.warning("美鸭梨手账 {} {}: HTTP {}", config.name, path, response.status_code)
                raise JournalUnavailable()
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 16 * 1024 * 1024:
                    logger.warning("美鸭梨手账 {} {}: stage=download reason=size_limit bytes={}", config.name, path, len(data))
                    raise JournalUnavailable()
            return bytes(data)
    def read(path):
        stage = "download"
        try:
            raw = fetch(path)
            stage = ("snappy" if path == "note/book/info" and not raw.lstrip().startswith((b"{", b"["))
                     else "json")
            data = decode_snappy_json(raw) if stage == "snappy" else json.loads(raw)
            if not isinstance(data, dict):
                logger.warning("美鸭梨手账 {} {}: stage=payload type={}", config.name, path, type(data).__name__)
                raise JournalUnavailable()
            _check_journal_status(data, config.name, path)
            return data
        except (JournalAuthExpired, JournalUnavailable):
            raise
        except (requests.RequestException, ValueError, PearPalDebugError) as exc:
            # Never log response bodies, credentials or request headers.
            logger.warning("美鸭梨手账 {} {}: stage={} error={}", config.name, path, stage, type(exc).__name__)
            raise JournalUnavailable() from None

    try:
        info = read("info/get").get("data")
        role = info.get("role") if isinstance(info, dict) else None
    except JournalUnavailable:
        role = None  # Optional profile metadata, not the source of game data.
    payload = read("note/book/info")
    snapshot = journal_snapshot(payload, role)
    key = snapshot["uid"]
    if config.name == "oversea":
        key = "oversea:" + key
        snapshot["accountKey"] = key
        zone = str(role.get("zone_id") or "") if isinstance(role, dict) else ""
        snapshot["wishTimezone"] = {"2": "Europe/Madrid", "6": "America/Los_Angeles"}.get(zone, "Asia/Shanghai")
    if expected_uid and key != expected_uid:
        raise ValueError("角色身份已改变，请重新登录")
    owned = payload["info_from_self"].get("magic_ball_list")
    matrix = None
    if isinstance(owned, list):
        try:
            matrix = suit_matrix(_sparkle_catalog(config), owned)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            pass  # A catalog outage must not discard a valid daily snapshot.
    with _database() as db:
        if not isinstance(role, dict) or not role:
            row = db.execute("SELECT snapshot FROM roles WHERE uid=?", (key,)).fetchone()
            if row:
                previous = json.loads(row[0])
                for field in ("name", "avatar", "wishTimezone"):
                    if previous.get(field):
                        snapshot[field] = previous[field]
        if matrix is not None:
            db.execute("INSERT OR REPLACE INTO sparkle_details VALUES (?,?)",
                       (key, json.dumps(matrix, ensure_ascii=False)))
        db.execute("INSERT OR REPLACE INTO roles VALUES (?,?)",
                   (key, json.dumps(snapshot, ensure_ascii=False)))
    logger.debug("美鸭梨手账 {} note/book/info: 快照已保存，数据时间戳={}", config.name, snapshot["asOf"])
    return {"uid": key}
