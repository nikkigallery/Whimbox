"""Infinity Nikki 服务器/区域判定（多实例支持）。

游戏有多个客户端，但它们都运行**同一个 exe 名** ``X6Game-Win64-Shipping.exe``，
甚至连 ``manifest.xml`` 里的 PackageName 都同为 ``com.infoldgames.infinitynikkien``。
窗口标题也不可靠（只反映游戏内语言：繁体→"無限暖暖  "，English→"Infinity Nikki  "）。

唯一稳定、抗改名的结构性标记，是 ``X6Game`` 文件夹**同级**的 ``product.db``，
其 ``name`` 字段编码了启动器变体（已在三台真实客户端验证）：

    {"name":"InfinityNikki Launcher"}        -> cn       (国服)
    {"name":"InfinityNikkiSteam Launcher"}   -> steam    (Steam 服)
    {"name":"InfinityNikkiGlobal Launcher"}  -> global   (国际服 / OS)
    {"name":"InfinityNikkiBili Launcher"}    -> bilibili (B 服，CN 区域独立客户端)

重要坑（已实测验证）：
- ``steam_api64.dll`` 在三台客户端的 Win64 目录里**都不存在**，不能用作 Steam 标记。
- Steam 版内层文件夹也叫 ``InfinityNikki``，与国服同名，纯路径 token 会撞；
  故必须以 ``product.db`` name 为准，路径只作兜底/交叉验证。
- B 服（Bilibili 渠道）是**独立客户端**：官方国服登录界面无 B 站入口（截图确认），
  且 B 服安装包（pkg.biligame.com 的 wxnnPCb_bilibili_*.exe，NSIS 格式）内嵌启动器
  版本资源 ProductName="InfinityNikkiBili Launcher"（静态扫描实锤，未安装）。
  product.db name 历来与启动器产品名一致，故判定 token 为 'bili'；
  装机后可读 product.db 做 100% 实锤，但静态证据已足够可信。

判定优先级：
    L0 (权威)  product.db name 字段（在游戏数据树内，改名也动不到）
    L1 (兜底)  扫描整条祖先路径里的已知 token
    L2 (默认)  其余一律回退 cn（即无限定词的 "InfinityNikki Launcher" 情况）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


# product.db name 关键字 -> 服务器标识（命中即返回，顺序即优先级）
SERVER_VARIANT_KEYWORDS: dict[str, list[str]] = {
    'steam': ['steam'],
    'global': ['global'],
    # B 服启动器产品名 "InfinityNikkiBili Launcher"（安装包静态扫描实锤）
    'bilibili': ['bili'],
    # 注意：'cn' 故意不列关键字——name 中无 steam/global/bili 且无其它限定词即视为国服
}

# 路径兜底关键字（扫描整条祖先链，小写匹配）
PATH_FALLBACK_KEYWORDS: dict[str, list[str]] = {
    'steam': ['steamapps', 'steamlibrary'],
    'global': ['infinitynikkiglobal'],
    'bilibili': ['infinitynikkibili'],
}

X6GAME_FOLDER = 'X6Game'
PRODUCT_DB = 'product.db'


def find_install_root(exe_path: str) -> Optional[str]:
    """返回安装根目录 = ``X6Game`` 文件夹的父目录。

    ``exe_path`` 通常为
    ``.../<install_root>/X6Game/Binaries/Win64/X6Game-Win64-Shipping.exe``。
    向上回溯直到找到名为 ``X6Game`` 的目录并返回其父目录；找不到返回 None。
    """
    p = Path(exe_path)
    for parent in p.parents:
        if parent.name.lower() == X6GAME_FOLDER.lower():
            return str(parent.parent)
    return None


def _read_product_db_name(install_root: Optional[str]) -> Optional[str]:
    if not install_root:
        return None
    db = Path(install_root) / PRODUCT_DB
    if not db.is_file():
        return None
    try:
        data = json.loads(db.read_text(encoding='utf-8', errors='strict'))
        name = data.get('name') if isinstance(data, dict) else None
        return name if isinstance(name, str) else None
    except Exception:
        # 极少情况下 product.db 可能不是严格 JSON：退化读取裸文本
        try:
            return Path(install_root).joinpath(PRODUCT_DB).read_text(
                encoding='utf-8', errors='ignore'
            ).strip()
        except Exception:
            return None


def detect_server(exe_path: str) -> str:
    """根据游戏 exe 路径判定 Infinity Nikki 服务器/区域。

    返回 ``'cn'`` / ``'steam'`` / ``'global'`` / ``'unknown'`` 之一。
    """
    install_root = find_install_root(exe_path)

    # ---- L0: product.db name（结构性，抗改名）----
    name = _read_product_db_name(install_root)
    if name:
        low = name.lower()
        if any(k in low for k in SERVER_VARIANT_KEYWORDS['steam']):
            return 'steam'
        if any(k in low for k in SERVER_VARIANT_KEYWORDS['global']):
            return 'global'
        if any(k in low for k in SERVER_VARIANT_KEYWORDS['bilibili']):
            return 'bilibili'
        return 'cn'  # 无 steam/global/bili 限定词 -> 国服

    # ---- L1: 路径 token 兜底 ----
    low_path = exe_path.lower()
    for server, keys in PATH_FALLBACK_KEYWORDS.items():
        if any(k in low_path for k in keys):
            return server

    # ---- L2: 默认 ----
    return 'cn'
