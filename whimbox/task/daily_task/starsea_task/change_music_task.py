from whimbox.common.cvars import ANCHOR_BOTTOM_LEFT, ANCHOR_CENTER
from whimbox.common.keybind import keybind
from whimbox.common.utils.asset_utils import AnchorPosi
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import STEP_NAME_FINISH, STATE_TYPE_FAILED, TaskTemplate, register_step
from whimbox.ui.page_assets import page_gramophone, page_main
from whimbox.ui.template.posi_manager import PosiTemplate
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import TextChangeMusic


# 留声机的文字区域，以 1920×1080 为基准；曲目和弹窗相对中心，底栏相对左下角。
def _area(name, bounds, anchor=ANCHOR_CENTER):
    return PosiTemplate(name=name, posi=AnchorPosi(*bounds, anchor=anchor))


_TRACK = _area("当前曲名", (248, 489, 825, 561))
_ROWS = [_area("相邻曲名", (x, y - 35, 825, y + 36))
         for x, y in ((248, 666), (248, 381), (294, 809), (294, 239))]
_PLAY = _area("曲目播放按钮", (38, 897, 338, 981), ANCHOR_BOTTOM_LEFT)
_SWITCH = _area("切换歌单", (818, 897, 1065, 981), ANCHOR_BOTTOM_LEFT)
_TITLE = _area("唱片详情标题", (810, 144, 1110, 237))
_ALBUM_PLAY = _area("唱片播放按钮", (578, 789, 938, 882))
_BADGES = _area("正在播放标记", (383, 633, 1560, 696))
_ALBUM_X = (491, 683, 875, 1067, 1259, 1451)
_SET, _CANCEL = "设为当前播放", "取消当前播放"


def _read(area, **kwargs):
    return "".join(itt.ocr_single_line(area, **kwargs).split())


def _play_state(area):
    state = _read(area)
    return state if state in (_SET, _CANCEL) else None


class ChangeMusicTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="change_music_task")

    def _wait(self, read, attempts=6):
        for i in range(attempts):
            if self.need_stop():
                break
            if value := read():
                return value
            if i + 1 < attempts:
                itt.delay(0.25, is_log=False)
        return None

    def _set_playing(self, area, *, replay=False):
        if self.need_stop():
            return False
        state = _read(area)
        if state == _CANCEL and replay:
            area.position.click()
            if not self._wait(lambda: _read(area) == _SET):
                return False
        elif state != _SET:
            return False
        if self.need_stop():
            return False
        area.position.click()
        return bool(self._wait(lambda: _read(area) == _CANCEL))

    def _change_music(self):
        if not self._wait(lambda: _read(_PLAY) in (_SET, _CANCEL) or _read(_SWITCH) == "切换歌单"):
            return False
        frame = itt.capture()
        if frame is None or not frame.size:
            return False
        before = _read(_TRACK, cap=frame)
        for row in _ROWS:
            if self.need_stop():
                return False
            # 已解锁曲名为亮白，未解锁曲名为灰色，不点击灰字。
            title = _read(row, cap=frame, hsv_limit=([0, 0, 215], [179, 60, 255]))
            if not title or title == before:
                continue
            row.position.click()
            if self._wait(lambda: _read(_TRACK) == title, attempts=4):
                state = self._wait(lambda: _play_state(_PLAY), attempts=3)
                if state == _CANCEL:
                    return True
                if state == _SET:
                    return self._set_playing(_PLAY)
            # 曲目列表会随点击滚动，不能再按旧截图的行坐标盲点。
            frame = itt.capture()
            if frame is None or not frame.size:
                return False

        if not self.need_stop() and _read(_PLAY) == _SET:
            return self._set_playing(_PLAY)
        if not self.need_stop() and _read(_SWITCH) == "切换歌单":
            _SWITCH.position.click()
            if not self._wait(lambda: _read(_TITLE) == "唱片详情"):
                # 只有能再次辨认歌单按钮，才在主页兜底；不能在未知界面盲点。
                return (not self.need_stop() and _read(_SWITCH) == "切换歌单"
                        and self._set_playing(_PLAY, replay=True))
            if _read(_ALBUM_PLAY) == _SET:
                return self._set_playing(_ALBUM_PLAY)
            badges = itt.ocr_and_detect_posi(_BADGES)
            badge = next((box for text, box in badges.items() if "".join(text.split()) == "正在播放"), None)
            active_x = _BADGES.position.x1 + (badge[0] + badge[2]) / 2 if badge else None
            for x in _ALBUM_X:
                if self.need_stop():
                    return False
                if active_x is not None and abs(x - active_x) < 96:
                    continue
                itt.move_and_click((x, 711), anchor=ANCHOR_CENTER)
                if self._wait(lambda: _read(_ALBUM_PLAY) == _SET, attempts=3):
                    return self._set_playing(_ALBUM_PLAY)
            # 回到当前播放的专辑；最后点到的锁定专辑不一定有播放按钮。
            if active_x is not None and not self.need_stop() and _read(_ALBUM_PLAY) != _CANCEL:
                itt.move_and_click((min(_ALBUM_X, key=lambda x: abs(x - active_x)), 711), anchor=ANCHOR_CENTER)
                self._wait(lambda: _read(_ALBUM_PLAY) == _CANCEL, attempts=3)
            if _read(_ALBUM_PLAY) in (_SET, _CANCEL):
                return self._set_playing(_ALBUM_PLAY, replay=True)
            if self.need_stop() or _read(_TITLE) != "唱片详情":
                return False
            itt.key_press("esc")
            if not self._wait(lambda: _read(_SWITCH) == "切换歌单"):
                return False
        return self._set_playing(_PLAY, replay=True)

    def _prompt(self):
        text = _read(TextChangeMusic.cap_area)
        return next((p for p in (TextChangeMusic.text, "更改音乐") if p in text), None)

    @register_step("更改音乐")
    def step1(self):
        prompt = self._wait(self._prompt, attempts=4)
        if not prompt and not self.need_stop() and ui_control.verify_page(page_main):
            # 到达路线终点但尚未进入交互范围，使用玩家配置的前进键微调一次。
            key = keybind.KEYBIND_FORWARD
            itt.key_down(key)
            try:
                itt.delay(0.18, is_log=False)
            finally:
                itt.key_up(key)
            prompt = self._wait(self._prompt, attempts=4)
        if self.need_stop():
            return STEP_NAME_FINISH
        if not prompt:
            message = "未找到留声机的编辑歌单提示"
        else:
            itt.key_press(keybind.KEYBIND_INTERACTION)
            if prompt == "更改音乐":  # 旧版没有歌单界面
                itt.delay(1, is_log=False)
                return
            if not ui_control.wait_for_page(page_gramophone):
                message = "未能进入留声机页面"
            elif self._change_music():
                return
            else:
                message = "未能确认留声机播放状态已切换"
        if not self.need_stop():
            self.update_task_result(status=STATE_TYPE_FAILED, message=message)
        return STEP_NAME_FINISH

if __name__ == "__main__":
    task = ChangeMusicTask(session_id="debug")
    print(task.task_run())