"""Isolated tests for whimbox.rpc_handle_group.

Mocks HANDLE_OBJ / list_game_instances / task_manager so no real game process,
win32, or running task is required.
"""
from __future__ import annotations

from unittest import mock

import whimbox.rpc_handle_group as hg


# ----------------------------------------------------------------------
# Fakes
# ----------------------------------------------------------------------

class FakeHandler:
    def __init__(self, binding, bind_result=True, auto_mode='single'):
        self._binding = binding
        self._bind_result = bind_result
        self._auto_mode = auto_mode
        self.calls = []

    def get_binding_info(self):
        return dict(self._binding)

    def bind_to_instance(self, pid):
        self.calls.append(('bind_to_instance', pid))
        return self._bind_result

    def bind_to_server(self, server):
        self.calls.append(('bind_to_server', server))
        return self._bind_result

    def auto_bind(self, default_server=None):
        self.calls.append(('auto_bind', default_server))
        return self._auto_mode

    def unbind(self):
        self.calls.append(('unbind',))


class FakeTaskManager:
    def __init__(self, active=False):
        self._active = active

    def has_active(self, session_id=None):
        return self._active


# ----------------------------------------------------------------------
# Pure function tests
# ----------------------------------------------------------------------

def test_suggest_bind_mode():
    assert hg.suggest_bind_mode([]) == 'no_instance'
    assert hg.suggest_bind_mode([{'pid': 1}]) == 'single'
    assert hg.suggest_bind_mode([{'pid': 1}, {'pid': 2}]) == 'multi'


def test_instances_signature():
    assert hg.instances_signature([]) == ''
    a = [{'pid': 1, 'server': 'cn', 'alive': True}]
    b = [{'pid': 2, 'server': 'global', 'alive': True}]
    assert hg.instances_signature(a) != hg.instances_signature(b)
    # 同集合、不同顺序 -> 稳定（排序后一致）
    assert hg.instances_signature([a[0], b[0]]) == hg.instances_signature([b[0], a[0]])
    # alive 翻转 -> 视为变化
    c = [{'pid': 1, 'server': 'cn', 'alive': False}]
    assert hg.instances_signature(a) != hg.instances_signature(c)


def test_server_label():
    assert hg.server_label('cn') == '国服'
    assert hg.server_label('steam') == 'Steam 服'
    assert hg.server_label('global') == '国际服'
    assert hg.server_label('bilibili') == 'B 服'
    assert hg.server_label('unknown') == 'unknown'
    assert hg.server_label('') == '未知'


# ----------------------------------------------------------------------
# handle_handle_method tests
# ----------------------------------------------------------------------

def _patch(handler=None, instances=None, active=False):
    fake_handler = handler or FakeHandler({'pid': 1, 'alive': True})
    fake_tm = FakeTaskManager(active=active)
    fake_list = lambda process_name=None: (instances if instances is not None else [])
    return mock.patch.multiple(
        hg,
        HANDLE_OBJ=fake_handler,
        list_game_instances=fake_list,
        task_manager=fake_tm,
    ), fake_handler, fake_tm


def test_list_instances():
    inst = [{'pid': 1001, 'server': 'cn'}]
    with _patch(instances=inst)[0]:
        out = hg.handle_handle_method('handle.list_instances', {})
    # 返回应带 server_label 富信息
    assert out == [{'pid': 1001, 'server': 'cn', 'server_label': '国服'}]


def test_list_instances_enriches_all_servers():
    inst = [
        {'pid': 1, 'server': 'cn'},
        {'pid': 2, 'server': 'steam'},
        {'pid': 3, 'server': 'global'},
        {'pid': 4, 'server': 'bilibili'},
    ]
    with _patch(instances=inst)[0]:
        out = hg.handle_handle_method('handle.list_instances', {})
    labels = [it['server_label'] for it in out]
    assert labels == ['国服', 'Steam 服', '国际服', 'B 服']


def test_get_binding_enriched():
    binding = {'pid': 123, 'alive': True, 'server': 'global'}
    with _patch(handler=FakeHandler(binding))[0]:
        out = hg.handle_handle_method('handle.get_binding', {})
    assert out['pid'] == 123
    assert out['server_label'] == '国际服'


def test_unbind_ok():
    fake_handler = FakeHandler({'pid': 1, 'alive': True})
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        out = hg.handle_handle_method('handle.unbind', {})
    assert out['ok'] is True
    assert fake_handler.calls == [('unbind',)]


def test_unbind_blocked_when_task_active():
    fake_handler = FakeHandler({'pid': 1, 'alive': True})
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=True)):
        try:
            hg.handle_handle_method('handle.unbind', {})
            assert False, 'expected ValueError'
        except ValueError as exc:
            assert '任务' in str(exc)
    assert fake_handler.calls == []


def test_get_binding():
    binding = {'pid': 123, 'alive': True}
    with _patch(handler=FakeHandler(binding))[0]:
        out = hg.handle_handle_method('handle.get_binding', {})
    assert out['pid'] == 123


def test_bind_instance_ok():
    fake_handler = FakeHandler({'pid': 2002, 'alive': True}, bind_result=True)
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        out = hg.handle_handle_method('handle.bind_instance', {'pid': 2002})
    assert out['ok'] is True
    assert out['binding']['pid'] == 2002
    assert fake_handler.calls == [('bind_to_instance', 2002)]


def test_bind_instance_missing_pid():
    with mock.patch.multiple(hg, HANDLE_OBJ=FakeHandler({}),
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        try:
            hg.handle_handle_method('handle.bind_instance', {})
            assert False, 'expected ValueError'
        except ValueError as exc:
            assert 'pid' in str(exc)


def test_bind_instance_blocked_when_task_active():
    fake_handler = FakeHandler({'pid': 1, 'alive': True})
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=True)):
        try:
            hg.handle_handle_method('handle.bind_instance', {'pid': 1001})
            assert False, 'expected ValueError'
        except ValueError as exc:
            assert '任务' in str(exc)
    # 护栏在调用 bind_to_instance 之前触发，不应有绑定动作
    assert fake_handler.calls == []


def test_bind_server_ok():
    fake_handler = FakeHandler({'pid': 1, 'alive': True}, bind_result=True)
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        out = hg.handle_handle_method('handle.bind_server', {'server': 'global'})
    assert out['ok'] is True
    assert fake_handler.calls == [('bind_to_server', 'global')]


def test_auto_bind_ok():
    fake_handler = FakeHandler({'pid': 1, 'alive': True}, auto_mode='multi')
    with mock.patch.multiple(hg, HANDLE_OBJ=fake_handler,
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        out = hg.handle_handle_method('handle.auto_bind', {'default_server': 'global'})
    assert out['mode'] == 'multi'
    assert fake_handler.calls == [('auto_bind', 'global')]


def test_unknown_method_returns_unhandled():
    with mock.patch.multiple(hg, HANDLE_OBJ=FakeHandler({}),
                             list_game_instances=lambda pn=None: [],
                             task_manager=FakeTaskManager(active=False)):
        assert hg.handle_handle_method('handle.nope', {}) is hg.UNHANDLED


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
