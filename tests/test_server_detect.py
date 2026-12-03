"""验证 detect_server() 在真实客户端与边界用例上的判定。

直接以文件路径加载 whimbox/common/server.py（纯标准库，无需激活 venv），
既验证三条真实 exe 路径（走 L0 product.db），也验证改名 / 缺 product.db /
不可识别路径等边界（走 L1 路径 token 与 L2 默认）。
"""
import importlib.util
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVER = os.path.join(_HERE, '..', 'whimbox', 'common', 'server.py')

_spec = importlib.util.spec_from_file_location('server', _SERVER)
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)
detect_server = server.detect_server

# (exe 路径, 期望服务器)
CASES = [
    # —— 真实客户端：走 L0 product.db name ——
    (r"M:\InfinityNikki\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "cn", "国服 product.db=InfinityNikki Launcher"),
    (r"O:\SteamLibrary\steamapps\common\Infinity Nikki\InfinityNikki\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "steam", "Steam 服 product.db=InfinityNikkiSteam Launcher"),
    (r"O:\InfinityNikkiGlobal\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "global", "国际服 product.db=InfinityNikkiGlobal Launcher"),
    # —— 边界：外层文件夹改名，product.db 仍在 X6Game 父目录（抗改名）——
    (r"D:\games\nikki_cn\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "cn", "改名国服 -> 默认 cn"),
    # —— 边界：缺 product.db，靠路径 token 兜底 ——
    (r"Z:\SteamLibrary\steamapps\common\X\Y\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "steam", "缺 product.db + 路径含 steamapps -> steam"),
    (r"Z:\some\InfinityNikkiGlobal\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "global", "缺 product.db + 路径含 InfinityNikkiGlobal -> global"),
    # —— 边界：缺 product.db 且无可识别路径 -> 默认 cn ——
    (r"Z:\mygame\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe",
     "cn", "缺 product.db 无 token -> 默认 cn"),
]

ok = True
width = max(len(c[0]) for c in CASES)
for exe, expected, desc in CASES:
    got = detect_server(exe)
    good = got == expected
    ok = ok and good
    tag = "OK  " if good else "FAIL"
    print(f"{tag} expect={expected:7} got={got:7} | {desc}")
    print(f"     path={exe}")

print("\n==== " + ("ALL PASS" if ok else "SOME FAILED") + " ====")
if not ok:
    sys.exit(1)

# ---------------------------------------------------------------
# 第二阶段：product.db name -> 服务器 映射（monkeypatch 掉文件读取，
# 覆盖暂无实机安装的 B 服等变体）
# ---------------------------------------------------------------
NAME_CASES = [
    ("InfinityNikki Launcher", "cn"),
    ("InfinityNikkiSteam Launcher", "steam"),
    ("InfinityNikkiGlobal Launcher", "global"),
    ("InfinityNikkiBili Launcher", "bilibili"),
]
ok2 = True
for name, expected in NAME_CASES:
    server._read_product_db_name = lambda root, _n=name: _n
    got = server.detect_server(r"X:\any\X6Game\Binaries\Win64\X6Game-Win64-Shipping.exe")
    good = got == expected
    ok2 = ok2 and good
    print(f"{'OK  ' if good else 'FAIL'} name={name!r:38} expect={expected:9} got={got}")

print("\n==== name 映射 " + ("ALL PASS" if ok2 else "SOME FAILED") + " ====")
sys.exit(0 if ok2 else 1)
