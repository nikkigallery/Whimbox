from whimbox.view_and_move.cvars import *
from whimbox.interaction.interaction_core import itt
from whimbox.ui.ui_assets import *
from whimbox.common.base_threading import AdvanceThreading
from whimbox.common.timer_module import AdvanceTimer
from whimbox.common.logger import logger
from whimbox.common.utils.img_utils import *
from whimbox.common.utils.posi_utils import *
from whimbox.common.keybind import keybind
import time
from enum import Enum

def lightspot_jump_ready(frame):
    """判断光斑连跳图标是否出现。"""
    if frame is None:
        return False
    return bool(itt.get_img_existence(
        IconMovementSpotJump,
        cap=crop(frame, IconMovementSpotJump.cap_posi),
    ))


def get_move_mode_in_game(ret_rate=False, cap=None) -> str:
    """判断当前的移动模式（目前只支持步行和跳跃）"""
    r = itt.get_img_existence(IconMovementWalk, ret_mode=IMG_RATE, cap=cap)
    if ret_rate:
        if r > 0.90:
            return MOVE_MODE_WALK, r
        else:
            return MOVE_MODE_JUMP, r
    else:
        if r > 0.90:
            return MOVE_MODE_WALK
        else:
            return MOVE_MODE_JUMP


class JumpState(Enum):
    IDLE = 0
    NORMAL_JUMP = 1
    PREPARE_DOUBLE_JUMP = 2
    DOUBLE_JUMP = 3
    PREPARE_THIRD_JUMP = 4
    THIRD_JUMP = 5

class JumpController(AdvanceThreading):
    LIGHTSPOT_WAIT_TIMEOUT = 2.2

    def __init__(self):
        super().__init__()
        self.while_sleep = 0.02
        self.normal_jump_timer = AdvanceTimer(0.3)
        self.prepare_double_jump_timer = AdvanceTimer(0.1)
        self.prepare_third_jump_timer = AdvanceTimer(0.36)
        self._jump_state = JumpState.IDLE
        self.needs_third_press = None
        self.float_begin_time = 0

    def is_jumping(self):
        return self._jump_state != JumpState.IDLE

    def is_float_jumping(self):
        return self._jump_state in (JumpState.DOUBLE_JUMP, JumpState.THIRD_JUMP)

    def _float_cancel_status(self, cancelled=lambda: False):
        """只有确认光斑图标消失后才允许用跳跃键取消漂浮。"""
        deadline = time.monotonic() + self.LIGHTSPOT_WAIT_TIMEOUT
        clear_frames = 0
        while time.monotonic() < deadline:
            if cancelled() or self.stop_threading_flag:
                return "cancelled"
            frame = itt.capture()
            if frame is None:
                return "unknown"
            walk_crop = crop(frame, IconMovementWalk.cap_posi)
            if get_move_mode_in_game(cap=walk_crop) == MOVE_MODE_WALK:
                return "landed"
            if lightspot_jump_ready(frame):
                clear_frames = 0
                time.sleep(0.1)
            else:
                clear_frames += 1
                if clear_frames >= 2:
                    return "safe"
                time.sleep(0.05)
        return "blocked"

    def clear_jump_state(self):
        self.normal_jump_timer.reset()
        self.prepare_double_jump_timer.reset()
        self.prepare_third_jump_timer.reset()
        self._jump_state = JumpState.IDLE
        self.float_begin_time = 0
        logger.debug('clear jump state')

    def detect_third_press(self, cancelled=lambda: False):
        """在原地试跳两次，判断当前套装是否需要第三按才能进入漂浮。"""
        if self.needs_third_press is not None:
            return True
        if get_move_mode_in_game() != MOVE_MODE_WALK:
            return False

        def wait(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if cancelled():
                    return False
                time.sleep(max(0, min(0.05, end - time.monotonic())))
            return not cancelled()

        def wait_for_ground(timeout):
            end = time.monotonic() + timeout
            consecutive = 0
            while time.monotonic() < end:
                if cancelled():
                    return False
                consecutive = consecutive + 1 if get_move_mode_in_game() == MOVE_MODE_WALK else 0
                if consecutive >= 2:
                    return True
                if not wait(0.08):
                    return False
            return False

        started = time.monotonic()
        try:
            itt.key_down(keybind.KEYBIND_JUMP)
            if not wait(0.3):
                return False
            itt.key_up(keybind.KEYBIND_JUMP)
            if not wait(0.1):
                return False
            itt.key_down(keybind.KEYBIND_JUMP)
            if not wait(0.08):
                return False
            itt.key_up(keybind.KEYBIND_JUMP)
            if not wait(max(0, started + 1.55 - time.monotonic())):
                return False

            landed = wait_for_ground(max(0, started + 2.95 - time.monotonic()))
            if cancelled():
                return False
            if not landed:
                # 两按已进入漂浮；先取消漂浮，再让角色落地。
                status = self._float_cancel_status(cancelled)
                if status == "landed":
                    landed = True
                elif status != "safe":
                    logger.warning('跳跃试跳时未能安全取消漂浮，本次不缓存跳跃模式')
                    return False
                else:
                    itt.key_press(keybind.KEYBIND_JUMP)
                    if not wait_for_ground(1.5):
                        logger.warning('跳跃试跳后未确认落地，本次不缓存跳跃模式')
                        return False
            self.needs_third_press = landed
            logger.info(f'跑图跳跃模式：{"三次按键进入漂浮" if landed else "两次按键进入漂浮"}')
            return True
        finally:
            itt.key_up(keybind.KEYBIND_JUMP)

    def start_jump(self):
        if self.is_jumping():
            logger.debug('already jumping')
            return
        itt.key_down(keybind.KEYBIND_JUMP)
        self.normal_jump_timer.reset()
        self.normal_jump_timer.start()
        self._jump_state = JumpState.NORMAL_JUMP
        logger.debug('start jump')

    def _prepare_double_jump(self):
        itt.key_up(keybind.KEYBIND_JUMP)
        self.prepare_double_jump_timer.reset()
        self.prepare_double_jump_timer.start()
        self._jump_state = JumpState.PREPARE_DOUBLE_JUMP
        logger.debug('prepare double jump')

    def _start_double_jump(self):
        itt.key_press(keybind.KEYBIND_JUMP)
        if self.needs_third_press:
            self.prepare_third_jump_timer.reset().start()
            self._jump_state = JumpState.PREPARE_THIRD_JUMP
        else:
            self.float_begin_time = time.time()
            self._jump_state = JumpState.DOUBLE_JUMP
        logger.debug('start double jump')

    def _start_third_jump(self):
        itt.key_press(keybind.KEYBIND_JUMP)
        self.float_begin_time = time.time()
        self._jump_state = JumpState.THIRD_JUMP
        logger.debug('start third jump and float')

    def try_little_jump(self):
        # 脱困的小跳只允许从地面发起，否则可能触发浮光垂梦的光斑连跳。
        deadline = time.monotonic() + 1.5
        grounded_frames = 0
        while grounded_frames < 2:
            if time.monotonic() >= deadline or self.stop_threading_flag:
                logger.warning('角色仍在空中，跳过脱困小跳以避免触发连跳')
                return False
            grounded_frames = grounded_frames + 1 if get_move_mode_in_game() == MOVE_MODE_WALK else 0
            if grounded_frames < 2:
                time.sleep(0.08)
        itt.key_down(keybind.KEYBIND_JUMP)
        try:
            time.sleep(0.2)
        finally:
            itt.key_up(keybind.KEYBIND_JUMP)
        return True

    def stop_jump(self):
        if self._jump_state == JumpState.IDLE:
            return
        if self._jump_state == JumpState.NORMAL_JUMP:
            itt.key_up(keybind.KEYBIND_JUMP)
            self.clear_jump_state()
            logger.debug('stop jump')
        elif self._jump_state in (JumpState.PREPARE_DOUBLE_JUMP, JumpState.PREPARE_THIRD_JUMP):
            self.clear_jump_state()
            logger.debug('stop prepare jump')
        elif self.is_float_jumping():
            if get_move_mode_in_game() == MOVE_MODE_JUMP:
                # 刚进入漂浮时先避开能力动作切换窗口；光斑仍在时再按跳跃会触发连跳。
                min_age = 0.30 if self.needs_third_press else 0.38
                remaining = min_age - (time.time() - self.float_begin_time)
                if remaining > 0:
                    time.sleep(remaining)
                status = self._float_cancel_status()
                if status == "safe":
                    itt.key_press(keybind.KEYBIND_JUMP)
                elif status == "blocked":
                    logger.warning('光斑连跳图标持续存在，跳过取消漂浮以避免误弹起')
            self.clear_jump_state()
            logger.debug('stop double jump')

    def switch_jump(self):
        if self._jump_state == JumpState.NORMAL_JUMP and self.normal_jump_timer.reached():
            self._prepare_double_jump()
        elif self._jump_state == JumpState.PREPARE_DOUBLE_JUMP and self.prepare_double_jump_timer.reached():
            self._start_double_jump()
        elif self._jump_state == JumpState.PREPARE_THIRD_JUMP and self.prepare_third_jump_timer.reached():
            self._start_third_jump()

    def loop(self):
        self.switch_jump()


class MoveController(AdvanceThreading):
    def __init__(self):
        super().__init__()
        self.while_sleep = 0.02
        self.move_ahead_timer = None
        self.is_moving = False
        self.last_posi = None
        self.last_posi_time = 0
        # self.move_speed = 12 # 默认移动速度：12px/s
        self.move_speed_list = [12 for i in range(5)]
        self.loop_time_list = [0.2 for i in range(5)]

    def _update_move_speed(self, speed):
        self.move_speed_list.append(speed)
        self.move_speed_list.pop(0)

    def _estimate_move_speed(self):
        # 去掉最大值和最小值，剩余取平均值
        return (sum(self.move_speed_list) - max(self.move_speed_list) - min(self.move_speed_list)) / (len(self.move_speed_list) - 2)

    def _update_loop_time(self, once_loop_time):
        self.loop_time_list.append(once_loop_time)
        self.loop_time_list.pop(0)

    def _estimate_loop_time(self):
        loop_time = (sum(self.loop_time_list) - max(self.loop_time_list) - min(self.loop_time_list)) / (len(self.loop_time_list) - 2)
        return round(loop_time, 2)

    def start_move_ahead(self, current_posi, target_posi, offset, once_loop_time):
        # 更新历史移动速度
        now_time = time.time()
        if self.last_posi != None:
            distance = euclidean_distance(self.last_posi, current_posi)
            if distance > 1:
                cost_time = now_time - self.last_posi_time
                move_speed = distance / cost_time
                self._update_move_speed(move_speed)
        self.last_posi = current_posi
        self.last_posi_time = now_time

        # 更新运行时间
        if once_loop_time > 0:
            self._update_loop_time(once_loop_time)

        # 估算移动时间
        speed = self._estimate_move_speed()
        target_dist = euclidean_distance(current_posi, target_posi)
        loop_time = self._estimate_loop_time()
        duration = target_dist / speed - loop_time
        if duration < 0.05:
            duration = 0.05

        # 开始移动
        self.start_simple_move_ahead(duration)
        # logger.debug(f'start move ahead, duration: {duration}, loop_time: {loop_time}')

    def start_simple_move_ahead(self, duration):
        itt.key_down(keybind.KEYBIND_FORWARD)
        self.is_moving = True
        self.move_ahead_timer = AdvanceTimer(duration).start()

    def stop_move_ahead(self):
        self.is_moving = False
        self.move_ahead_timer = None
        self.last_posi = None # 让下次开始移动时，速度延用停止移动前的估算速度
        itt.key_up(keybind.KEYBIND_FORWARD)
        # logger.debug('stop move ahead')

    def switch_move(self):
        if self.is_moving and self.move_ahead_timer.reached():
            itt.key_up(keybind.KEYBIND_FORWARD)
            self.is_moving = False

    def loop(self):
        self.switch_move()

if __name__ == "__main__":
    # jump_controller = JumpController()
    # jump_controller.start()
    # while True:
    #     jump_controller.start_jump()
    #     time.sleep(1)
    #     jump_controller.stop_jump()
    #     time.sleep(3)

    while True:
        print(get_move_mode_in_game(ret_rate=True))
        time.sleep(0.3)
