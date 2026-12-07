"""在当前幻境列表中选关，只有心愿补做允许改选其他关卡。"""
from whimbox.common.utils.ui_utils import scroll_find_click
from whimbox.task.task_template import STATE_TYPE_FAILED, STEP_NAME_FINISH
from whimbox.ui.ui_assets import AreaBlessHuanjingLevelsSelect


def select_trial_level(task, first, fallback_levels):
    candidates = [first, *(fallback_levels or ())]
    for index, option in enumerate(candidates):
        if task.need_stop():
            return STEP_NAME_FINISH
        name = option.partition("|")[0].strip()  # 魔物配置可能带材料说明
        task.log_to_gui(f"选择试炼：{name}")
        if scroll_find_click(AreaBlessHuanjingLevelsSelect, name, str_match_mode=1):
            task.level_name = name
            if fallback_levels is not None:
                task.fallback_levels = candidates[index + 1:]
            return None  # 进入原有的挑战流程
        if task.need_stop():
            return STEP_NAME_FINISH
        if fallback_levels is None:  # 用户明确指定的关卡：保留原重试行为
            raise RuntimeError(f"未找到{name}")
        task.log_to_gui(f"列表中未找到{name}")
    task.update_task_result(status=STATE_TYPE_FAILED, message="未找到可挑战的试炼")
    return STEP_NAME_FINISH


def retry_missing_quick_play(task, reason="未找到快速挑战按钮"):
    """按钮尚未点击：只返回选关步骤，不退出幻境或重新进入副本。"""
    if task.need_stop():
        return STEP_NAME_FINISH
    if task.fallback_levels is None:
        # 指定试炼：原地重选同一关一次，耗尽后不能换到别的关卡。
        task.fallback_levels = []
        task.log_to_gui(f"{task.level_name}{reason}，在当前列表重试一次")
    elif task.fallback_levels:
        previous = task.level_name
        task.level_name, *task.fallback_levels = task.fallback_levels
        task.log_to_gui(f"{previous}{reason}，在当前列表改试{task.level_name}")
    else:
        task.update_task_result(status=STATE_TYPE_FAILED, message=f"{task.level_name}{reason}")
        return STEP_NAME_FINISH
    return "step2"
