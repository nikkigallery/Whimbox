"""Isolated tests for multi-instance binding logic in handle_lib.

No real game process or live window is required: WindowManager and
enumerate_game_instances are faked, so the test is hermetic.
"""
from __future__ import annotations

from unittest import mock

import whimbox.common.handle_lib as hl


# ----------------------------------------------------------------------
# Fakes
# ----------------------------------------------------------------------

class FakeWindowManager:
    """Duck-typed WindowManager: pid -> {handle, title, alive}."""

    def __init__(self, mapping: dict):
        self._map = mapping  # pid -> dict(handle, title, alive)

    def find_process(self, process_name, pid):
        return self._map.get(pid, {}).get('handle', 0)

    def get_pid(self, native_handle, process_name):
        if not native_handle:
            return None
        for pid, v in self._map.items():
            if v.get('handle') == native_handle:
                return pid
        return None

    def is_alive(self, handle):
        if not handle:
            return False
        for v in self._map.values():
            if v.get('handle') == handle:
                return v.get('alive', True)
        return True

    def get_window_title(self, handle):
        for v in self._map.values():
            if v.get('handle') == handle:
                return v.get('title')
        return None


class FakePathManager:
    def get_process_name(self):
        return 'X6Game-Win64-Shipping.exe'

    def get_window_titles(self):
        return ['Infinity Nikki  ']


# Canonical running instances used across tests.
INSTANCES = [
    (1001, r'M:/InfinityNikki/X6Game/Binaries/Win64/X6Game-Win64-Shipping.exe', 'cn'),
    (2002, r'O:/InfinityNikkiGlobal/X6Game/Binaries/Win64/X6Game-Win64-Shipping.exe', 'global'),
    (3003, r'O:/SteamLibrary/steamapps/common/Infinity Nikki/InfinityNikki/X6Game/Binaries/Win64/X6Game-Win64-Shipping.exe', 'steam'),
]

MAPPING = {
    1001: {'handle': 9001, 'title': 'Infinity Nikki  ', 'alive': True},
    2002: {'handle': 9002, 'title': 'Infinity Nikki  ', 'alive': True},
    3003: {'handle': 9003, 'title': 'Infinity Nikki  ', 'alive': True},
}


def _make_handler():
    return hl.ProcessHandler(process_name='X6Game-Win64-Shipping.exe')


# ----------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------

def test_auto_bind_no_instance():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=[]):
        h = _make_handler()
        mode = h.auto_bind()
        assert mode == 'no_instance', mode
        assert h.pid is None
        assert not h.is_alive()


def test_auto_bind_single():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES[:1]):
        h = _make_handler()
        mode = h.auto_bind()
        assert mode == 'single', mode
        assert h.pid == 1001
        assert h.is_alive()


def test_auto_bind_multi_default_server_present():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES), \
         mock.patch.object(hl, '_get_default_server', return_value='global'):
        h = _make_handler()
        mode = h.auto_bind()
        assert mode == 'multi', mode
        assert h.pid == 2002  # global 的首个实例


def test_auto_bind_multi_default_server_absent_falls_back_to_first():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES), \
         mock.patch.object(hl, '_get_default_server', return_value='bilibili'):
        h = _make_handler()
        mode = h.auto_bind()
        assert mode == 'multi', mode
        assert h.pid == 1001  # 首个实例（cn）


def test_auto_bind_multi_default_server_none_falls_back_to_first():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES), \
         mock.patch.object(hl, '_get_default_server', return_value=''):
        h = _make_handler()
        mode = h.auto_bind()
        assert mode == 'multi', mode
        assert h.pid == 1001


def test_bind_to_instance_hit():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()):
        h = _make_handler()
        ok = h.bind_to_instance(2002)
        assert ok is True
        assert h.pid == 2002
        assert h.is_alive()


def test_bind_to_instance_miss():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()):
        h = _make_handler()
        ok = h.bind_to_instance(9999)
        assert ok is False
        assert h.pid is None


def test_bind_to_server_hit():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES):
        h = _make_handler()
        ok = h.bind_to_server('steam')
        assert ok is True
        assert h.pid == 3003


def test_bind_to_server_miss():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES):
        h = _make_handler()
        ok = h.bind_to_server('bilibili')
        assert ok is False


def test_list_game_instances_rich():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()), \
         mock.patch.object(hl, 'enumerate_game_instances', return_value=INSTANCES):
        items = hl.list_game_instances()
        assert len(items) == 3
        by_pid = {it['pid']: it for it in items}
        for pid, exe, server in INSTANCES:
            it = by_pid[pid]
            assert it['exe'] == exe
            assert it['server'] == server
            assert it['handle'] == MAPPING[pid]['handle']
            assert it['title'] == 'Infinity Nikki  '
            assert it['alive'] is True


def test_get_binding_info():
    with mock.patch.object(hl, 'get_window_manager', return_value=FakeWindowManager(MAPPING)), \
         mock.patch.object(hl, 'get_path_manager', return_value=FakePathManager()):
        h = _make_handler()
        h.bind_to_instance(2002)
        info = h.get_binding_info()
        assert info['pid'] == 2002
        assert info['handle'] == 9002
        assert info['alive'] is True
        assert info['title'] == 'Infinity Nikki  '
        # detect_server 依赖 psutil 解析真实 exe，假 pid 不可解析 -> None（不崩溃）
        assert info['server'] is None


def test_get_default_server_does_not_raise():
    # 真实读取配置（未配置应回退空串），确认不抛异常
    val = hl._get_default_server()
    assert isinstance(val, str)


if __name__ == '__main__':
    tests = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    ok = True
    for t in tests:
        try:
            t()
            print(f'PASS  {t.__name__}')
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f'FAIL  {t.__name__}: {exc}')
    print('\n==== ' + ('ALL PASS' if ok else 'SOME FAILED') + ' ====')
    raise SystemExit(0 if ok else 1)
