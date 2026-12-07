"""星海拾光「召唤流星」：从任务卡定位到对应的用户路线，不生成路线。"""
import math
import time

from whimbox.common.cvars import ANCHOR_BOTTOM_CENTER, ANCHOR_CENTER
from whimbox.common.scripts_manager import scripts_manager
from whimbox.common.utils.asset_utils import AnchorPosi
from whimbox.common.utils.img_utils import crop
from whimbox.common.utils.ui_utils import back_to_page_main
from whimbox.interaction.interaction_core import itt
from whimbox.map.detection.bigmap import predict_bigmap
from whimbox.map.detection.cvars import MAP_NAME_STARSEA
from whimbox.map.map import nikki_map
from whimbox.task.navigation_task.auto_path_task import AutoPathTask
from whimbox.task.task_template import STEP_NAME_FINISH, STATE_TYPE_FAILED, TaskTemplate, register_step
from whimbox.ui.page_assets import page_bigmap, page_xhsg
from whimbox.ui.template.posi_manager import PosiTemplate
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import AreaXhsgTaskText, IconBigMapMaxScale, IconXhsgTaskFinished

METEOR_TARGETS = (
    ("星海拾光_召唤流星1", (2732.0, 1908.4)),  # 星梦群屿·主岛
    ("星海拾光_召唤流星2", (3031.6, 2028.0)),  # 星梦群屿·主岛
    ("星海拾光_召唤流星3", (2518.4, 1570.4)),  # 繁星之滨
    ("星海拾光_召唤流星4", (1783.6, 1804.4)),  # 无界枢纽
)
_GO = PosiTemplate(name="流星立即前往", posi=AnchorPosi(375, 675, 1920, 1050, anchor=ANCHOR_BOTTOM_CENTER))
_TITLE = PosiTemplate(name="呼唤流星标题", posi=AnchorPosi(135, 780, 750, 843, anchor=ANCHOR_BOTTOM_CENTER))


def select_meteor_route(position):
    distances = sorted((math.dist(position, target), name) for name, target in METEOR_TARGETS)
    (first, name), (second, _) = distances[:2]
    return name if first < 50 and second - first >= 16 else None


class MeteorTask(TaskTemplate):
    def __init__(self, session_id, card_pos):
        super().__init__(session_id=session_id, name="xinghai_meteor_task")
        self.card_pos = card_pos

    def _wait(self, check, timeout=5):
        deadline = time.monotonic() + timeout
        while not self.need_stop() and time.monotonic() < deadline:
            if result := check():
                return result
            itt.delay(0.25, is_log=False)
        return None

    def _open_target(self):
        ui_control.goto_page(page_xhsg)
        itt.move_and_click(self.card_pos, anchor=ANCHOR_CENTER)

        def go_button():
            text = "".join(itt.ocr_single_line(AreaXhsgTaskText).split())
            if "1次流星" not in text or itt.get_img_existence(IconXhsgTaskFinished):
                return None
            return next((box for label, box in itt.ocr_and_detect_posi(_GO).items()
                         if "".join(label.split()) == "立即前往"), None)

        box = self._wait(go_button)
        if box is None or self.need_stop():
            return False
        _GO.position.click(target_box=box)

        def has_call_dialog():
            return "呼唤流星" in "".join(itt.ocr_single_line(_TITLE).split())
        if not self._wait(has_call_dialog, timeout=8) or self.need_stop():
            return False
        itt.move_and_click((1699, 811), anchor=ANCHOR_BOTTOM_CENTER)  # 呼唤流星面板右侧关闭按钮
        return self._wait(lambda: ui_control.verify_page(page_bigmap) and not has_call_dialog())

    def _locate(self):
        nikki_map.maximize_bigmap_scale()  # 只缩放，不能拖动或回到玩家位置
        anchor = None
        last_position = None

        def stable_route():
            nonlocal anchor, last_position
            frame = itt.capture()
            if (frame is None or not frame.size or not page_bigmap.is_current_page(itt, cap=frame)
                    or not itt.get_img_existence(IconBigMapMaxScale, cap=crop(frame, IconBigMapMaxScale.cap_posi))):
                anchor = None
                return None
            p = predict_bigmap(frame, MAP_NAME_STARSEA)
            last_position = tuple(map(float, p.position))
            # 取命中点自身的相似度；整图最高分不一定来自这个点。
            x, y = map(round, p.selected_result_location)
            valid = (0 <= y < p.result.shape[0] and 0 <= x < p.result.shape[1]
                     and p.result[y, x] >= 0.6 and p.similarity_local >= 0.01)
            name = select_meteor_route(last_position) if valid else None
            if not name:
                anchor = None
            elif not anchor or anchor[0] != name or math.dist(last_position, anchor[1]) > 6:
                anchor = name, last_position, time.monotonic()
            elif time.monotonic() - anchor[2] >= 0.6:
                return name
            return None

        name = self._wait(stable_route, timeout=10)
        return name, last_position

    @register_step("识别召唤流星路线")
    def step1(self):
        if not self._open_target():
            message = "未能从召唤流星任务卡打开目标地图"
        else:
            name, position = self._locate()
            if not name:
                message = f"未能稳定匹配四个流星点位，最后地图中心：{position}"
            else:
                self.log_to_gui(f"流星点位：{position[0]:.1f}, {position[1]:.1f} → {name}")
                record = scripts_manager.query_path(path_name=name, return_one=True)
                if record is None:
                    message = f"已识别流星点位，尚未安装路线「{name}」"
                elif record.info.map != MAP_NAME_STARSEA:
                    message = f"路线「{name}」不是星海路线"
                elif not self.need_stop() and back_to_page_main() and not self.need_stop():
                    result = AutoPathTask(session_id=self.session_id, path_record=record).task_run()
                    self.update_task_result(status=result.status, message=result.message)
                    return STEP_NAME_FINISH
                else:
                    message = "未能返回主界面，未启动流星路线"
        if not self.need_stop():
            self.update_task_result(status=STATE_TYPE_FAILED, message=message)
        return STEP_NAME_FINISH
    
if __name__ == "__main__":
    task = MeteorTask(session_id="debug", card_pos=None)
    name, position = task._locate()
    print(name)
    print(position)
    
