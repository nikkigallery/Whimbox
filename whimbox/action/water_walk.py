import time

from whimbox.ability.ability import ability_manager
from whimbox.ability.cvar import ABILITY_NAME_WATER_WALK
from whimbox.interaction.interaction_core import itt
from whimbox.task.task_template import (
    STATE_TYPE_FAILED,
    STATE_TYPE_SUCCESS,
    STEP_NAME_FINISH,
    TaskTemplate,
    register_step,
)
from whimbox.ui.ui_assets import IconAbilityWaterWalk, IconAbilityWaterWalkQuit

_CONFIRM_FRAMES = 2
_POLL_INTERVAL = 0.3
_START_TIMEOUT = 10.0
_END_TIMEOUT = 8.0


def _wait_for_condition(check_fn, need_stop_fn, timeout: float, confirm_frames: int = _CONFIRM_FRAMES) -> bool:
    deadline = time.monotonic() + timeout
    streak = 0
    while not need_stop_fn() and time.monotonic() < deadline:
        if check_fn():
            streak += 1
            if streak >= confirm_frames:
                return True
        else:
            streak = 0
        time.sleep(_POLL_INTERVAL)
    return False


class WaterWalkStartTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="WaterWalkStartTask")

    @register_step("开启水上漫步")
    def step1(self):
        if ability_manager.check_current_ability(IconAbilityWaterWalkQuit):
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="水上漫步能力已处于开启状态")
            return

        if not ability_manager.change_ability(ABILITY_NAME_WATER_WALK):
            self.update_task_result(status=STATE_TYPE_FAILED, message="切换水上漫步能力失败")
            return STEP_NAME_FINISH

        if ability_manager.check_current_ability(IconAbilityWaterWalkQuit):
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="水上漫步能力已处于开启状态")
            return

        if not _wait_for_condition(
            lambda: ability_manager.check_current_ability(IconAbilityWaterWalk),
            self.need_stop,
            timeout=1.5,
            confirm_frames=1,
        ):
            if self.need_stop():
                return
            self.update_task_result(status=STATE_TYPE_FAILED, message="未检测到水上漫步能力图标")
            return STEP_NAME_FINISH

        itt.right_click()
        if _wait_for_condition(
            lambda: ability_manager.check_current_ability(IconAbilityWaterWalkQuit),
            self.need_stop,
            timeout=_START_TIMEOUT,
        ):
            itt.delay(1.0, comment="等待水上漫步开启后摇结束")
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="水上漫步能力开启成功")
            return

        if not self.need_stop():
            self.update_task_result(status=STATE_TYPE_FAILED, message="未确认水上漫步能力开启")

    def handle_finally(self):
        pass


class WaterWalkEndTask(TaskTemplate):
    def __init__(self, session_id):
        super().__init__(session_id=session_id, name="WaterWalkEndTask")

    @register_step("结束水上漫步")
    def step1(self):
        if not ability_manager.check_current_ability(IconAbilityWaterWalkQuit):
            if ability_manager.check_current_ability(IconAbilityWaterWalk):
                self.update_task_result(status=STATE_TYPE_SUCCESS, message="水上漫步能力未开启，无需结束")
                return
            self.update_task_result(status=STATE_TYPE_FAILED, message="当前未处于水上漫步状态，无法结束")
            return STEP_NAME_FINISH

        itt.right_click()
        if _wait_for_condition(
            lambda: ability_manager.check_current_ability(IconAbilityWaterWalk),
            self.need_stop,
            timeout=_END_TIMEOUT,
        ):
            itt.delay(1.0, comment="等待水上漫步结束后摇结束")
            self.update_task_result(status=STATE_TYPE_SUCCESS, message="水上漫步能力结束成功")
            return

        if not self.need_stop():
            self.update_task_result(status=STATE_TYPE_FAILED, message="未确认水上漫步能力结束")

    def handle_finally(self):
        pass


if __name__ == "__main__":
    ability_manager.init_need_ability([ABILITY_NAME_WATER_WALK])
    print(WaterWalkStartTask(session_id="debug").task_run())
    time.sleep(5)
    print(WaterWalkEndTask(session_id="debug").task_run())
