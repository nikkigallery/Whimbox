"""领取商城中的每周免费奖励。"""

from whimbox.common.utils.ui_utils import scroll_find_click, skip_get_award
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH, TaskTemplate, register_step
from whimbox.ui.page_assets import page_shop
from whimbox.ui.ui import ui_control
from whimbox.ui.ui_assets import AreaDialog, AreaShopItem, AreaShopMeauList


class WeeklyShopTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="weekly_shop_task")

    def _fail(self, message):
        if not self.need_stop():
            self.update_task_result(status=STATE_TYPE_FAILED, message=message)
        return STEP_NAME_FINISH

    def _open_section(self, name):
        if not scroll_find_click(AreaShopMeauList, name):
            return False
        itt.delay("animation")
        itt.wait_until_stable(threshold=0.97)
        return not self.need_stop()

    def _confirm_free_gift(self):
        for _ in range(4):
            if self.need_stop():
                return False
            if scroll_find_click(AreaDialog, "确认", need_scroll=False):
                return True
            itt.delay(0.3, is_log=False)
        return False

    @register_step("前往商城")
    def step_enter_shop(self):
        ui_control.goto_page(page_shop)

    @register_step("领取收藏家之函")
    def step1(self):
        if not self._open_section("收藏家之函"):
            if self.need_stop():
                return STEP_NAME_FINISH
            self.log_to_gui("未找到商城分类「收藏家之函」，继续领取甄选礼包")
            return
        if not scroll_find_click(AreaShopItem, "领取", need_scroll=False):
            if not self.need_stop():
                self.log_to_gui("收藏家之函暂无可领取物品")
            return
        if not skip_get_award():
            return self._fail("未检测到收藏家之函的领奖界面")
        if self.need_stop():
            return STEP_NAME_FINISH
        itt.wait_until_stable(threshold=0.97)
        self.log_to_gui("已领取收藏家之函")

    @register_step("领取甄选礼包")
    def step2(self):
        if not self._open_section("甄选礼包"):
            return self._fail("未找到商城分类「甄选礼包」")

        claimed = 0
        # 每次先找当前可见的礼包；找不到时，滚动搜索直到商品列表不再变化。
        while not self.need_stop() and scroll_find_click(AreaShopItem, "免费", hsv_limit=[(0,0,245),(180,20,255)], scroll_distance=50):
            if not self._confirm_free_gift():
                return self._fail("未找到免费礼包弹窗中的「确认」按钮")
            if not skip_get_award():
                return self._fail("未检测到免费礼包的领奖界面")
            claimed += 1
            if self.need_stop():
                return STEP_NAME_FINISH
            itt.wait_until_stable(threshold=0.97)

        if not self.need_stop():
            self.update_task_result(message=f"商城领取完成，已领取 {claimed} 个免费甄选礼包")


if __name__ == "__main__":
    task = WeeklyShopTask(session_id="debug")
    task.step2()
