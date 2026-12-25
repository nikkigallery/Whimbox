'''朝夕心愿一条龙'''

from datetime import date

from whimbox.task.task_template import *
from whimbox.task import daily_task
from whimbox.task.mira_crown_task.mira_crown_task import MiraCrownTask
from whimbox.task.shop_task.weekly_shop_task import WeeklyShopTask
from whimbox.task.daily_task.cvar import *
from whimbox.task.common_task.start_game_task import StartGameTask
from whimbox.common.task_resolution import has_resolution_session, prepare_game_resolution, resolution_session
from whimbox.task.common_task.close_game_task import CloseGameTask
from whimbox.event_bus import emit_event
from whimbox.task.common_task.change_account_task import ChangeAccountTask
from whimbox.task.common_task.enter_game_task import EnterGameTask
from whimbox.task.macro_task.run_macro_task import RunMacroTask
from whimbox.task.navigation_task.auto_path_task import AutoPathTask
from whimbox.map.detection.cvars import MAP_NAME_HOME, MAP_NAME_MIRALAND, MAP_NAME_UNSUPPORTED
from whimbox.map.convert import convert_GameLoc_to_PngMapPx
from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.common.scripts_manager import scripts_manager
from whimbox.task.daily_task.xinghai_run_task import XinghaiRunTask
from whimbox.ui.page_assets import page_bigmap, page_main
from whimbox.ui.ui import ui_control
from whimbox.common.energy_allocation import DEFAULT_ITEMS, normalize_energy_items, realm_preferences
from whimbox.task.daily_task.double_activity import iter_energy_steps, credited_runs
from whimbox.ability.ability import ability_manager
from whimbox.ability.cvar import ABILITY_NAME_SHAPESHIFTING, ABILITY_NAME_SNOW, ABILITY_NAME_SYLVAN_GLOW
from whimbox.action.magnet import MagnetTask
from whimbox.action.snow import SnowTask
from whimbox.action.sylvan_glow import SylvanGlowTask


DEFAULT_STEP_CONFIG = [
    ("step_weekly_shop", "step_weekly_shop", "领取商城奖励"),
    ("step_dig", "step_dig", "美鸭梨挖掘"),
    ("step_mail", "step_mail", "领取邮件奖励"),
    ("step_redeem_codes", "step_redeem_codes", "领取兑换码"),
    ("step_home_task", "step_home_task", "家园日常"),
    ("step_energy_allocation", "step_energy_allocation", "体力分配与朝夕心愿"),
    ("step_xinghai_run", "step4", "星光结晶收集"),
    ("step_xinghai", "step5", "星海拾光"),
    ("step_mira_crown", "step6", "奇迹之冠巅峰赛"),
    ("step_monthly_pass", "step7", "奇迹之旅"),
]

STEP_RESULT_SUCCESS = "success"
STEP_RESULT_FAILED = "failed"
STEP_RESULT_SKIPPED = "skipped"

ENERGY_REALM_LABELS = {
    "weekly": "周本",
    "monster": "魔物试炼幻境",
    "bless": "祝福闪光幻境",
    "material": "素材激化幻境",
}

PERSISTENT_ABILITY_OPTIONS = {
    "扇套（化万相）": ABILITY_NAME_SHAPESHIFTING,
    "姜饼人套（幸福雪未融）": ABILITY_NAME_SNOW,
    "引蝶套（栖林沐光）": ABILITY_NAME_SYLVAN_GLOW,
}


class AllInOneTask(TaskTemplate):
    @resolution_session()
    def task_run(self):
        self._track_dashboard = True
        return super().task_run()

    def __init__(self, session_id, defer_finish_actions=None):
        self.defer_finish_actions = defer_finish_actions
        super().__init__(session_id=session_id, name="all_in_one_task")
        self.is_already_in_game = False
        self.is_in_home = True
        self._reset_account_result_state()
        self.change_account_enabled = global_config.get_bool("OneDragon", "change_account", False)
        self.finish_actions = self._load_finish_actions()
        self.persistent_abilities = self._load_persistent_abilities()
        self.account_list = []
        self.finished_account_list = []
        self.current_account = ""
        self.account_results = []
        self.default_step_enabled = self._load_default_step_enabled()
        try:
            self.energy_items = normalize_energy_items(
                global_config.get("OneDragonEnergyAllocation", "items", DEFAULT_ITEMS)
            )
        except ValueError as exc:
            logger.warning(f"体力分配配置无效，恢复默认配置: {exc}")
            self.energy_items = normalize_energy_items(DEFAULT_ITEMS)
        self.pre_custom_steps = self._load_custom_steps("OneDragonPreCustomSteps")
        self.post_custom_steps = self._load_post_custom_steps()
        self._rebuild_step_order()

    def _load_default_step_enabled(self):
        return {
            key: global_config.get_bool("OneDragonDefaultSteps", key)
            for key, _, _ in DEFAULT_STEP_CONFIG
        }

    def _load_persistent_abilities(self):
        selected = global_config.get("OneDragon", "persistent_abilities", [])
        if not isinstance(selected, list):
            return []
        return [ability for label, ability in PERSISTENT_ABILITY_OPTIONS.items() if label in selected]

    def _load_finish_actions(self):
        raw_actions = global_config.get("OneDragon", "auto_close_game", [])
        if isinstance(raw_actions, list):
            valid_actions = {"关闭游戏", "关闭奇想盒", "关机"}
            return {
                str(action) for action in raw_actions
                if str(action) in valid_actions
            }

        # 兼容尚未经过配置迁移的旧布尔值。
        enabled = (
            raw_actions is True
            or isinstance(raw_actions, str)
            and raw_actions.lower() in ("true", "1", "yes", "on")
        )
        return {"关闭游戏", "关闭奇想盒"} if enabled else set()

    def _load_custom_steps(self, section_name):
        raw_items = global_config.get(section_name, "items", [])
        if not isinstance(raw_items, list):
            return []

        items = []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            step_id = str(raw_item.get("id") or "").strip()
            step_type = str(raw_item.get("type") or "").strip()
            if not step_id or step_type not in ("path", "macro"):
                continue
            script_name = str(raw_item.get("script_name") or "").strip()
            if not script_name:
                continue
            items.append(
                {
                    "id": step_id,
                    "enabled": bool(raw_item.get("enabled", True)),
                    "type": step_type,
                    "script_name": script_name,
                }
            )
        return items

    def _load_post_custom_steps(self):
        post_items = self._load_custom_steps("OneDragonPostCustomSteps")
        if post_items:
            return post_items
        if self._load_custom_steps("OneDragonPreCustomSteps"):
            return post_items
        return self._load_custom_steps("OneDragonCustomSteps")

    def _rebuild_step_order(self):
        step_order = ["step_start_game"]

        if self.change_account_enabled:
            step_order.append("step_change_account")
        else:
            step_order.append("step_enter_game")
        step_order.append("step_identify_uid")

        if any(step.get("enabled", True) for step in self.pre_custom_steps):
            step_order.append("step_pre_custom_steps")

        if self.default_step_enabled.get("step_weekly_shop", False):
            step_order.append("step_weekly_shop")

        if self.default_step_enabled.get("step_dig", True):
            step_order.append("step_dig")

        if self.default_step_enabled.get("step_mail", True):
            step_order.append("step_mail")

        if self.default_step_enabled.get("step_redeem_codes", True):
            step_order.append("step_redeem_codes")

        if self.persistent_abilities:
            step_order.append("step_enable_persistent_abilities")

        if self.default_step_enabled.get("step_home_task", True):
            step_order.append("step_home_task")

        step_order.extend(
            step_name for key, step_name, _ in DEFAULT_STEP_CONFIG
            if key not in ("step_weekly_shop", "step_dig", "step_mail", "step_redeem_codes", "step_home_task")
            and self.default_step_enabled.get(key, True)
        )

        if any(step.get("enabled", True) for step in self.post_custom_steps):
            step_order.append("step_post_custom_steps")

        if self.change_account_enabled:
            step_order.append("step_finish_account")

        step_order.append("step8")

        if self.finish_actions:
            step_order.append("step_finish_actions")
            
        self.step_order = step_order

    def _reset_account_result_state(self):
        self._dashboard_account = None
        self.step_errors = {}
        self.default_step_states = {
            key: STEP_RESULT_SKIPPED for key, _, _ in DEFAULT_STEP_CONFIG
        }
        self.default_step_states["step_zhaoxi"] = STEP_RESULT_SKIPPED
        self.energy_failed_items = []
        self.has_meteor_today = False
        self.bless_sparkle_full = False
        self.pre_custom_step_results = []
        self.post_custom_step_results = []

    def _current_result_data(self):
        return {
            "default_steps": dict(self.default_step_states),
            "step_errors": dict(self.step_errors),
            "energy_failed_items": list(self.energy_failed_items),
            "has_meteor_today": self.has_meteor_today,
            "bless_sparkle_full": self.bless_sparkle_full,
            "pre_custom_steps": [dict(item) for item in self.pre_custom_step_results],
            "post_custom_steps": [dict(item) for item in self.post_custom_step_results],
        }

    def _snapshot_current_account_result(self):
        self.account_results.append({"account_name": self.current_account, **self._current_result_data()})
        self._reset_account_result_state()

    def _record_dashboard_step(self, label, status, reason=""):
        if not getattr(self, "_track_dashboard", False):
            return
        try:
            from whimbox.dashboard import record_step
            clean_reason = str(reason or "").strip() if status == STEP_RESULT_FAILED else ""
            changed = (
                record_step(self._dashboard_account, label, status, clean_reason)
                if clean_reason
                else record_step(self._dashboard_account, label, status)
            )
            if changed:
                emit_event("event.dashboard.changed", {})
        except Exception as exc:
            logger.warning(f"保存看板任务记录失败：{type(exc).__name__}")

    def _set_default_step_result(self, key, task_result):
        status = getattr(task_result, "status", "")
        if status == STATE_TYPE_SUCCESS:
            self.default_step_states[key] = STEP_RESULT_SUCCESS
            # self.log_to_gui(task_result.message)
        elif status == STATE_TYPE_STOP:
            self.default_step_states[key] = STEP_RESULT_SKIPPED
        else:
            self.default_step_states[key] = STEP_RESULT_FAILED
        if status != STATE_TYPE_STOP:
            labels = {k: title for k, _, title in DEFAULT_STEP_CONFIG}
            title = labels.get(key, "朝夕心愿")
            raw_message = str(getattr(task_result, "message", "") or "").strip()
            if self.default_step_states[key] == STEP_RESULT_FAILED:
                self.step_errors[title] = raw_message or "未完成"
            else:
                self.step_errors.pop(title, None)
            self._record_dashboard_step(
                title,
                self.default_step_states[key],
                reason=raw_message if self.default_step_states[key] == STEP_RESULT_FAILED else "",
            )

    def _append_custom_step_result(self, result_list, step, status, message=""):
        if status in (STEP_RESULT_SUCCESS, STEP_RESULT_FAILED):
            self._record_dashboard_step(
                self._get_custom_step_title(step),
                status,
                reason=message if status == STEP_RESULT_FAILED else "",
            )
        result_list.append(
            {
                "id": step.get("id", ""),
                "type": step.get("type", ""),
                "script_name": step.get("script_name", ""),
                "status": status,
                "message": message,
            }
        )

    def _get_custom_step_title(self, step):
        step_type = step.get("type")
        script_name = step.get("script_name") or ""
        if step_type == "path":
            return f"执行跑图脚本：{script_name}" if script_name else "执行跑图脚本"
        if step_type == "macro":
            return f"执行宏脚本：{script_name}" if script_name else "执行宏脚本"
        return f"不支持的步骤类型：{step_type}"

    def _run_custom_path(self, script_name):
        path_record = scripts_manager.query_path(path_name=script_name, return_one=True)
        if path_record is None:
            return TaskResult(status=STATE_TYPE_FAILED, message=f"路线\"{script_name}\"不存在")
        return AutoPathTask(self.session_id, path_record=path_record).task_run()

    def _run_custom_macro(self, script_name):
        macro_record = scripts_manager.query_macro(script_name, is_play_music=False, return_one=True)
        if macro_record is None:
            return TaskResult(status=STATE_TYPE_FAILED, message=f"宏\"{script_name}\"不存在")
        return RunMacroTask(self.session_id, macro_filename=macro_record.info.name).task_run()

    def _run_custom_step(self, step):
        step_type = step.get("type")
        if step_type == "path":
            return self._run_custom_path(step.get("script_name", ""))
        if step_type == "macro":
            return self._run_custom_macro(step.get("script_name", ""))
        return TaskResult(status=STATE_TYPE_FAILED, message=f"不支持的步骤类型：{step_type}")

    @staticmethod
    def _format_default_summary_line(status, label):
        if status == STEP_RESULT_SUCCESS:
            return f"✅{label}已完成"
        if status == STEP_RESULT_SKIPPED:
            return f"⏭️{label}已跳过"
        return f"❌{label}未完成"

    def _format_custom_summary_line(self, item):
        title = self._get_custom_step_title(item)
        status = item.get("status", STEP_RESULT_SKIPPED)
        message = str(item.get("message") or "").strip()
        if status == STEP_RESULT_SUCCESS:
            return f"✅{title}成功"
        if status == STEP_RESULT_SKIPPED:
            return f"⏭️{title}已跳过"
        if message:
            return f"❌{title}失败：{message}"
        return f"❌{title}失败"

    def _format_account_summary_lines(self, account_result):
        return [f"账号{account_result.get('account_name', 1)}：", *self._format_result_summary_lines(account_result)]

    def _format_result_summary_lines(self, result_data):
        msg_lines = []
        default_steps = result_data.get("default_steps", {})
        for key, _, label in DEFAULT_STEP_CONFIG:
            status = default_steps.get(key, STEP_RESULT_SKIPPED)
            if key == "step_energy_allocation":
                line = self._format_default_summary_line(status, "体力分配")
                failed_items = result_data.get("energy_failed_items", [])
                if status == STEP_RESULT_FAILED and failed_items:
                    line += f"：{'、'.join(failed_items)}"
                msg_lines.append(line)
                msg_lines.append(self._format_default_summary_line(
                    default_steps.get("step_zhaoxi", STEP_RESULT_SKIPPED), "朝夕心愿"
                ))
                continue
            msg_lines.append(self._format_default_summary_line(status, label))

        if result_data.get("has_meteor_today"):
            msg_lines.append("❗发现今日有巨陨星❗")

        if result_data.get("bless_sparkle_full"):
            msg_lines.append("❗祝福闪光已满，请及时清理，避免无法继续获取❗")

        pre_custom_steps = result_data.get("pre_custom_steps", [])
        if pre_custom_steps:
            msg_lines.append("前置步骤：")
            for item in pre_custom_steps:
                msg_lines.append(self._format_custom_summary_line(item))

        post_custom_steps = result_data.get("post_custom_steps", [])
        if post_custom_steps:
            msg_lines.append("后置步骤：")
            for item in post_custom_steps:
                msg_lines.append(self._format_custom_summary_line(item))

        return msg_lines

    def _run_custom_steps(self, steps, result_list):
        for step in steps:
            if not step.get("enabled", True):
                self._append_custom_step_result(result_list, step, STEP_RESULT_SKIPPED)
                continue

            self.log_to_gui(self._get_custom_step_title(step))
            task_result = self._run_custom_step(step)
            status = getattr(task_result, "status", "")
            message = str(getattr(task_result, "message", "") or "")

            if status == STATE_TYPE_SUCCESS:
                self._append_custom_step_result(result_list, step, STEP_RESULT_SUCCESS, message)
                continue

            if status == STATE_TYPE_STOP:
                self._append_custom_step_result(
                    result_list,
                    step,
                    STEP_RESULT_SKIPPED,
                    message or "任务已停止",
                )
                self.update_task_result(status=STATE_TYPE_STOP, message=message or "任务已停止")
                return STEP_NAME_FINISH

            self._append_custom_step_result(result_list, step, STEP_RESULT_FAILED, message)
        return None

    def check_in_home(self):
        if not self.is_in_home:
            return
        self.log_to_gui("检查是否在家园")
        from whimbox.map.map import nikki_map
        if not nikki_map.small_map_init_flag:
            nikki_map.reinit_smallmap()
        if nikki_map.map_name == MAP_NAME_HOME:
            self.log_to_gui("传送到大世界")
            loc = convert_GameLoc_to_PngMapPx([-13172.34765625, -54273.6171875], MAP_NAME_MIRALAND)
            nikki_map.bigmap_tp(loc, MAP_NAME_MIRALAND)
        self.is_in_home = False

    @register_step("自动启动游戏")
    def step_start_game(self):
        start_game_task = StartGameTask(session_id=self.session_id)
        task_result = start_game_task.task_run()
        if task_result.status == STATE_TYPE_SUCCESS:
            if task_result.message == "已成功进入游戏":
                self.is_already_in_game = True
        else:
            self.update_task_result(STATE_TYPE_FAILED, task_result.message)
            return STEP_NAME_FINISH

    @ register_step("")
    def step_enter_game(self):
        if not self.is_already_in_game:
            task_result = EnterGameTask(session_id=self.session_id).task_run()
            if task_result.status != STATE_TYPE_SUCCESS:
                self.update_task_result(STATE_TYPE_FAILED, task_result.message)
                return STEP_NAME_FINISH
        return "step_identify_uid"

    @register_step("识别搭配师编号")
    def step_identify_uid(self):
        import cv2
        import re
        from whimbox.dashboard import resolve_game_account
        from whimbox.interaction.interaction_core import itt, ocr

        # 普通登录、已在游戏内和多账号切换都会在进入游戏后汇合于此。
        if has_resolution_session():
            # Logging in again can reset the client size without replacing its HWND.
            prepare_game_resolution(entered_game=True, recheck=True)
            shape_ok, width, height = HANDLE_OBJ.check_shape()
            logger.info(f"当前游戏分辨率：{width}x{height}")
            if not shape_ok:
                self.update_task_result(STATE_TYPE_FAILED, f"当前游戏分辨率：{width}x{height}，奇想盒只支持16:9或16:10")
                return STEP_NAME_FINISH
            if width > 2560 or width < 1920:
                self.log_to_gui(f"❗当前游戏分辨率：{width}x{height}。推荐使用1920x1080窗口模式。")

        uid = previous = None
        try:
            for attempt in range(5):
                if attempt:
                    time.sleep(0.25)
                frame = itt.capture()
                if frame is None:
                    break
                if not frame.size:
                    continue
                roi = cv2.resize(frame[-45:, :260], None, fx=2, fy=2)
                text = ocr.get_all_texts(roi, mode=1)
                match = re.search(r"UID[:：]?([1-9][0-9]{8})", "".join(text.split()), re.I)
                if match and match[1] == previous:
                    uid = previous
                    logger.info(f"已识别游戏 UID：{uid}")
                    break
                previous = match[1] if match else None
        except Exception as exc:
            logger.debug(f"看板未识别到搭配师编号：{type(exc).__name__}")
        self._dashboard_account = uid or ("local:" + (self.current_account or "未识别账号"))
        try:
            self._dashboard_account = resolve_game_account(self.current_account, uid)
            if uid and self.current_account:
                emit_event("event.dashboard.changed", {})
        except Exception as exc:
            logger.warning(f"看板账号关联不可用：{type(exc).__name__}")

    @register_step("")
    def step_weekly_shop(self):
        if date.today().weekday() != 0:
            self.log_to_gui("商城奖励仅周一领取，跳过本步骤")
            return
        self.log_to_gui("领取商城奖励")
        task_result = WeeklyShopTask(session_id=self.session_id).task_run()
        self._set_default_step_result("step_weekly_shop", task_result)

    @register_step("美鸭梨挖掘")
    def step_dig(self):
        dig_task = daily_task.DigTaskV2(session_id=self.session_id)
        task_result = dig_task.task_run()
        self._set_default_step_result("step_dig", task_result)

    @register_step("领取邮件奖励")
    def step_mail(self):
        mail_task = daily_task.MailTask(session_id=self.session_id)
        task_result = mail_task.task_run()
        self._set_default_step_result("step_mail", task_result)

    @register_step("领取兑换码")
    def step_redeem_codes(self):
        redeem_task = daily_task.RedeemCodesTask(
            session_id=self.session_id,
            account=self._dashboard_account,
        )
        task_result = redeem_task.task_run()
        self._set_default_step_result("step_redeem_codes", task_result)

    @register_step("自动打开常驻能力")
    def step_enable_persistent_abilities(self):
        if self.need_stop():
            return
        try:
            ui_control.ensure_page(page_main)
            ready, message = ability_manager.init_need_ability(self.persistent_abilities)
        except Exception:
            if not self.need_stop():
                logger.exception("常驻能力轮盘初始化失败")
                self.log_to_gui("常驻能力轮盘初始化失败，跳过本步骤", is_error=True)
            return
        if not ready:
            self.log_to_gui(message, is_error=True)
            return

        ability_tasks = {
            ABILITY_NAME_SHAPESHIFTING: MagnetTask,
            ABILITY_NAME_SNOW: SnowTask,
            ABILITY_NAME_SYLVAN_GLOW: SylvanGlowTask,
        }
        for ability in self.persistent_abilities:
            if self.need_stop():
                return
            result = ability_tasks[ability](session_id=self.session_id).task_run()
            if result.status == STATE_TYPE_STOP:
                return

    @register_step("开始家园日常")
    def step_home_task(self):
        home_task = AutoPathTask(session_id=self.session_id, path_name="家园日常")
        task_result = home_task.task_run()
        self._set_default_step_result("step_home_task", task_result)

        self.log_to_gui("检测是否有巨陨星")
        ui_control.goto_page(page_bigmap)
        from whimbox.interaction.interaction_core import itt
        from whimbox.ui.ui_assets import AreaBigMapMeteorText
        text = itt.ocr_single_line(AreaBigMapMeteorText)
        if "巨陨星" in text:
            self.log_to_gui("今日有巨陨星❗")
            self.has_meteor_today = True

    @staticmethod
    def _format_energy_dashboard_label(item):
        kind, target, count = item["type"], item["target"], item["count"]
        bonus_prefix = "双倍 · " if "bonus_energy" in item else ""
        if kind == "weekly":
            target_text = "、".join(target) if isinstance(target, (list, tuple)) else str(target)
            return f"体力分配 · {bonus_prefix}周本（{target_text}）"
        count_label = f"{count}次" if count != "remaining" else "消耗剩余"
        realm_label = ENERGY_REALM_LABELS.get(kind, kind)
        return f"体力分配 · {bonus_prefix}{realm_label}（{target} · {count_label}）"

    @register_step("按顺序分配体力")
    def step_energy_allocation(self):
        enabled = [item for item in self.energy_items if item["enabled"]]
        planned_realm_types = {item["type"] for item in enabled if item["type"] in ("material", "bless", "monster")}
        self.energy_failed_items = []
        self.default_step_states["step_zhaoxi"] = STEP_RESULT_SKIPPED
        energy_ran = False
        stopped = False
        claim_zhaoxi_reward = False
        credits = {}
        prefs = realm_preferences(global_config)
        for item, keep_page in iter_energy_steps(enabled, prefs, credits, self.need_stop, self.log_to_gui):
            if self.need_stop():
                stopped = True
                break
            kind, target, count = item["type"], item["target"], item["count"]
            if kind == "weekly":
                if not target:
                    continue
                task = daily_task.WeeklyRealmTask(session_id=self.session_id, realm_target=target,
                                                 **({"max_runs": count} if "bonus_energy" in item else {}))
            elif kind == "monster":
                task = daily_task.MonsterTask(
                    session_id=self.session_id, level_name=target, count=count, keep_page=keep_page
                )
            elif kind == "bless":
                task = daily_task.BlessTask(
                    session_id=self.session_id, level_name=target, count=count, keep_page=keep_page
                )
            elif kind == "material":
                task = daily_task.JihuaTask(
                    session_id=self.session_id, target_material=target, count=count, keep_page=keep_page
                )
            else:
                claim_zhaoxi_reward = True
                task = daily_task.ZhaoxiTask(
                    session_id=self.session_id, energy_allocation_mode=True, reward_phase="prepare",
                    planned_realm_types=planned_realm_types,
                )
            if kind == "zhaoxi":
                self.log_to_gui("体力分配：完成朝夕心愿")
            elif kind == "weekly":
                prefix = "双倍活动优先" if "bonus_energy" in item else "体力分配"
                self.log_to_gui(f"{prefix}：周本（{'、'.join(target)}）")
            else:
                count_label = f"{count}次" if count != "remaining" else "消耗剩余能量"
                prefix = "双倍活动优先" if "bonus_energy" in item else "体力分配"
                self.log_to_gui(f"{prefix}：{target} {count_label}")
            energy_ran |= kind in ENERGY_REALM_LABELS
            result = task.task_run()
            result_data = result.data if isinstance(result.data, dict) else {}
            self.bless_sparkle_full |= bool(result_data.get("bless_sparkle_full"))
            if result.status == STATE_TYPE_STOP:
                stopped = True
                break
            if kind != "weekly" and "bonus_energy" in item and result.status == STATE_TYPE_SUCCESS and not self.need_stop():
                credits[kind, target] = credited_runs(item, self.log_to_gui)
            if kind in ENERGY_REALM_LABELS:
                dashboard_label = self._format_energy_dashboard_label(item)
                if result.status == STATE_TYPE_SUCCESS:
                    self._record_dashboard_step(dashboard_label, STEP_RESULT_SUCCESS)
                else:
                    label = ENERGY_REALM_LABELS[kind]
                    if kind != "weekly":
                        label += f"（{target}）"
                    if label not in self.energy_failed_items:
                        self.energy_failed_items.append(label)
                    err_msg = str(getattr(result, "message", "") or "").strip()
                    self.step_errors[f"体力分配 · {label}"] = err_msg or "未完成"
                    self._record_dashboard_step(dashboard_label, STEP_RESULT_FAILED, reason=err_msg)
        self.default_step_states["step_energy_allocation"] = (
            STEP_RESULT_FAILED if self.energy_failed_items
            else STEP_RESULT_SKIPPED if stopped or not energy_ran else STEP_RESULT_SUCCESS
        )
        if claim_zhaoxi_reward and not stopped and not self.need_stop():
            self.log_to_gui("体力分配：领取朝夕心愿奖励")
            result = daily_task.ZhaoxiTask(
                session_id=self.session_id, energy_allocation_mode=True, reward_phase="claim"
            ).task_run()
            # 只以最后重新读取心愿分数的结果汇总，不受副本失败或准备阶段影响。
            self._set_default_step_result("step_zhaoxi", result)

    @register_step("收集星光结晶")
    def step4(self):
        xinghai_run_task = XinghaiRunTask(session_id=self.session_id)
        task_result = xinghai_run_task.task_run()
        self._set_default_step_result("step_xinghai_run", task_result)

    @register_step("开始完成星海拾光")
    def step5(self):
        xinghai_task = daily_task.XinghaiTask(session_id=self.session_id)
        task_result = xinghai_task.task_run()
        self._set_default_step_result("step_xinghai", task_result)

    @register_step("开始完成奇迹之冠巅峰赛")
    def step6(self):
        mira_crown_task = MiraCrownTask(session_id=self.session_id)
        if mira_crown_task.check_mira_crown():
            self.check_in_home()
            task_result = mira_crown_task.task_run()
            self._set_default_step_result("step_mira_crown", task_result)
        else:
            self._set_default_step_result("step_mira_crown", TaskResult(
                status=STATE_TYPE_SUCCESS, message="奇迹之冠巅峰赛已做过，直接跳过"
                ))

    @register_step("领取奇迹之旅奖励")
    def step7(self):
        self.check_in_home()
        monthly_pass_task = daily_task.MonthlyPassTask(session_id=self.session_id)
        task_result = monthly_pass_task.task_run()
        self._set_default_step_result("step_monthly_pass", task_result)

    @register_step("执行前置自定义步骤")
    def step_pre_custom_steps(self):
        return self._run_custom_steps(self.pre_custom_steps, self.pre_custom_step_results)

    @register_step("执行后置自定义步骤")
    def step_post_custom_steps(self):
        return self._run_custom_steps(self.post_custom_steps, self.post_custom_step_results)

    def _quit_to_login(self):
        from whimbox.ui.ui_assets import ButtonExit, TextExitBackLoginButton
        from whimbox.ui.page_assets import page_esc
        from whimbox.common.utils.ui_utils import wait_until_appear_then_click
        ui_control.goto_page(page_esc)
        if wait_until_appear_then_click(ButtonExit):
            time.sleep(0.5)
            if wait_until_appear_then_click(TextExitBackLoginButton):
                return True
        return False

    @register_step("切换账号")
    def step_change_account(self):
        if self.is_already_in_game and len(self.account_list) == 0:
            if not self._quit_to_login():
                self.log_to_gui("返回登录界面失败，只完成当前账号一条龙", is_error=True)
                return

        task_result = ChangeAccountTask(
            session_id=self.session_id,
            account_list=self.account_list,
            finished_account_list=self.finished_account_list
        ).task_run()

        if task_result.status == STATE_TYPE_STOP:
            self.update_task_result(status=STATE_TYPE_STOP, message=task_result.message or "任务已停止")
            return STEP_NAME_FINISH
        if task_result.status == STATE_TYPE_SUCCESS:
            result_data = task_result.data if isinstance(task_result.data, dict) else {}
            if result_data.get("no_remaining_account"):
                self.log_to_gui("未找到未完成账号，多账号一条龙结束")
                return "step8"
            self.current_account = result_data.get("current_account", "")
            if not self.current_account:
                self.log_to_gui("未识别到切换账号，多账号一条龙结束")
                return "step8"
            return
        else:
            self.update_task_result(status=STATE_TYPE_FAILED, message=task_result.message)
            return STEP_NAME_FINISH

    @register_step("当前账号一条龙已完成")
    def step_finish_account(self):
        self.is_in_home = True # 重置是否在家园的状态
        self._snapshot_current_account_result()
        self.finished_account_list.append(self.current_account)
        if len(self.account_list) <= len(self.finished_account_list):
            return "step8"

        self.log_to_gui("返回登录界面，准备切换账号")
        if self._quit_to_login():
            return "step_change_account"
        else:
            return "step8"

    @register_step("一条龙结束")
    def step8(self):
        if self.change_account_enabled:
            msg_lines = ["任务结果如下："]
            for account_result in self.account_results:
                msg_lines.append("================")
                msg_lines.extend(self._format_account_summary_lines(account_result))
            self.update_task_result(
                message="\n".join(msg_lines),
                data=self.account_results,
            )
            return

        result_data = self._current_result_data()
        msg_lines = ["任务结果如下：", *self._format_result_summary_lines(result_data)]
        self.update_task_result(
            message="\n".join(msg_lines),
            data=result_data,
        )

    @register_step("执行一条龙结束操作")
    def step_finish_actions(self):
        if "关闭游戏" in self.finish_actions:
            task_result = CloseGameTask(self.session_id).task_run()
            if task_result.status == STATE_TYPE_STOP:
                self.update_task_result(status=STATE_TYPE_STOP, message=task_result.message or "任务已停止")
                return STEP_NAME_FINISH
            if task_result.status != STATE_TYPE_SUCCESS:
                self.update_task_result(status=STATE_TYPE_FAILED, message=task_result.message or "关闭游戏失败")
                return STEP_NAME_FINISH

        quit_app = "关闭奇想盒" in self.finish_actions
        shutdown_computer = "关机" in self.finish_actions
        if quit_app or shutdown_computer:
            actions = {
                "reason": "one_dragon_completed",
                "session_id": self.session_id,
                "quit_app": quit_app,
                "shutdown_computer": shutdown_computer,
            }
            if self.defer_finish_actions is None:
                emit_event("event.app.finish_actions", actions)
            else:
                self.defer_finish_actions(actions)

    def handle_finally(self):
        # 有可能最后一步是关闭游戏，要额外判断一下避免finally时报错
        if HANDLE_OBJ.is_alive():
            return super().handle_finally()

if __name__ == "__main__":
    task = AllInOneTask(session_id="debug")
    # result = task.task_run()
    # task._quit_to_login()
    task.is_already_in_game = True
    task.step_change_account()
    # print(result.to_dict())
    # task.step_check_in_home()
    # task.step_home_task()
