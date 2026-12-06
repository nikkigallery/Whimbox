"""True-background 穿梭大冒险 (Shuttle Adventure) auto-loop task.

Production form of ``tests/optimal_hotkey_tester.py``. The loop:

  SEEK_F           send F every ``seek_interval`` until the window is pure black
  WAIT_BLACK_END   wait until colour returns (0,0,0 -> non-black)
  OPTIMAL          run the Q script's Optimal W/D sequence
  WAIT_NEXT_BLACK  wait for the mini-game's own ending transition
  -> colour returns, next round, back to SEEK_F

Two properties make this a *background* task (unlike every other Whimbox
task): no ``set_foreground()`` anywhere, and no screenshot-to-screen capture.
Keys go out as PostMessage with scan codes; transition detection uses
PrintWindow + DIB, which keeps working when the game window is fully covered.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.common.logger import logger
from whimbox.interaction.bg_color import WindowPixelProbe
from whimbox.interaction.bg_cursor_guard import CursorGuard
from whimbox.interaction.bg_dialogue_start import find_start_game_option
from whimbox.interaction.bg_failure_recovery import click_at_window, find_exit_button
from whimbox.interaction.bg_input import post_key_bg
from whimbox.task.minigame_task.calibration import (
    TIMELINE_PATH,
    analyze_timeline,
    clamp_rounds,
    load_calibration,
    save_calibration,
)
from whimbox.task.task_template import (
    STATE_TYPE_SUCCESS,
    STATE_TYPE_STOP,
    TaskResult,
    TaskTemplate,
    register_step,
)

VK = {"F": 0x46, "W": 0x57, "D": 0x44}

# (label, delay in ms) - copied verbatim from the Q script's Optimal mode.
OPTIMAL_STEPS = [
    ("delay_start", 3000),
    ("W_down", 0),
    ("delay_350", 350),
    ("D_down", 0),
    ("delay_800", 800),
    ("D_up", 0),
    ("delay_5100", 5100),
    ("D_down", 0),
    ("delay_1700", 1700),
    ("D_up", 0),
    ("delay_2500", 2500),
    ("W_up", 0),
]

PHASE_IDLE = "IDLE"
PHASE_SEEK = "SEEK_F"
PHASE_WAIT_END = "WAIT_BLACK_END"
PHASE_OPTIMAL = "OPTIMAL"
PHASE_WAIT_NEXT = "WAIT_NEXT_BLACK"

from pathlib import Path

# __file__ = <root>/whimbox/task/minigame_task/shuttle_adventure_task.py
# parents[3] = <root>
_LOG_DIR = str(Path(__file__).resolve().parents[3] / "logs")

# The Q script's accounting: 600 gained per round, 100 entry fee, 500 net.
PPLUG_GAIN_PER_ROUND = 600
PPLUG_FEE_PER_ROUND = 100
# Nominal fallback only; measured 28.169s/round on 2026-12-01 (6 valid gaps,
# one manually-finished round excluded). Real runs use the cached calibration.
SECS_PER_ROUND_OPTIMAL = 28.2
DEFAULT_MAX_ROUNDS = 267
# After the Optimal W/D sequence, the ending transition normally arrives in
# ~4s. If the pure-black transition has not appeared within this window the
# mini-game was lost ("挑战失败"); we match the "退出" button and click it.
FAIL_WAIT_SEC = 40.0

# Single active background task is enough: Whimbox binds one game instance.
_ACTIVE_TASK: "ShuttleAdventureTask | None" = None


def get_bg_status() -> dict[str, object]:
    """Snapshot for the ``bg.status`` RPC used by the sub-page."""
    task = _ACTIVE_TASK
    if task is None:
        # Idle page still needs to show whether a cached calibration exists.
        calibration = load_calibration() or {}
        avg = float(calibration.get("avg_sec_per_round", 0) or 0)
        return {
            "running": False,
            "phase": "IDLE",
            "round": 0,
            "max_rounds": 0,
            "elapsed_sec": 0,
            "eta_sec": 0,
            "avg_sec_per_round": round(avg, 1),
            "eta_source": "calibrated" if avg else "nominal",
            "sample_rounds": int(calibration.get("samples", 0) or 0),
            "failed_rounds": 0,
            "calibrating": False,
            "calibration_target": 0,
            "calibration_at": calibration.get("calibrated_at"),
            "calibration_delay_scale": calibration.get("delay_scale"),
            "remaining_rounds": 0,
            "pplug_gain": 0,
            "pplug_fee": 0,
            "pplug_net": 0,
            "estimated_pplug": 0.0,
            "hwnd": 0,
            "pid": 0,
            "dry_run": False,
            "cursor_restores": 0,
        }
    return task.get_progress()


def _is_black(color: tuple[int, int, int] | None) -> bool:
    """Transition black is exact (0,0,0); dark hair/costume never renders pure black."""
    return color is not None and color[0] == 0 and color[1] == 0 and color[2] == 0


class ShuttleAdventureTask(TaskTemplate):
    """Background auto-loop for the 穿梭大冒险 mini-game."""

    def __init__(
        self,
        session_id: str,
        delay_scale: float = 1.0,
        hz: float = 20.0,
        hold: float = 0.1,
        seek_interval: float = 0.1,
        confirm: int = 2,
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        dry_run: bool = False,
        initial_pplug: float = 0.0,
        ending_action: str = "none",
        in_game_action: str = "none",
        allow_shutdown: bool = False,
        calibration_only: bool = False,
        recalibrate: bool = False,
        calibration_rounds: int = 8,
        fail_wait_sec: float = FAIL_WAIT_SEC,
        recovery_click: bool = True,
        handle_first_dialogue: bool = True,
        cursor_guard: bool = True,
        **_: Any,
    ):
        super().__init__(session_id=session_id, name="shuttle_adventure_bg")
        self.delay_scale = max(0.1, float(delay_scale))
        self.period = 1.0 / max(1.0, float(hz))
        self.hold = max(0.01, float(hold))
        self.seek_interval = max(0.02, float(seek_interval))
        self.confirm = max(1, int(confirm))
        self.max_rounds = max(1, min(267, int(max_rounds)))
        self.dry_run = bool(dry_run)
        self.initial_pplug = float(initial_pplug)
        self.ending_action = str(ending_action).lower()
        self.in_game_action = str(in_game_action).lower()
        self.allow_shutdown = bool(allow_shutdown)
        self._completed_normally = False
        self.fail_wait_sec = max(5.0, float(fail_wait_sec))
        self.recovery_click = bool(recovery_click)
        self.handle_first_dialogue = bool(handle_first_dialogue)
        self.cursor_guard_enabled = bool(cursor_guard)
        self._cursor_guard: CursorGuard | None = None
        self.cursor_restores = 0
        self.failed_rounds = 0
        self._wait_next_since: float | None = None

        # Round-time calibration: a cached measurement is reused by default;
        # only a missing/invalid cache (or an explicit recalibrate) runs the
        # 5-10 round calibration.  Dry runs never calibrate because no real
        # mini-game rounds are played.
        self.calibration_only = bool(calibration_only)
        self.recalibrate = bool(recalibrate)
        self._calibration = None if self.recalibrate else load_calibration()
        self._calibrating = self._calibration is None
        if self.calibration_only:
            self._calibrating = True
            self._calibration = None
            self.max_rounds = clamp_rounds(calibration_rounds)
        self._calibration_target = clamp_rounds(calibration_rounds) if self._calibrating else 0
        if self.dry_run or self.max_rounds < 5:
            self._calibrating = False
            self._calibration_target = 0
        self._avg_sec = self._calibrated_avg(self._calibration)

        self._round_times: list[float] = []

        self.hwnd = HANDLE_OBJ.get_handle()
        self.pid = HANDLE_OBJ.pid
        if not self.hwnd:
            raise RuntimeError("没有已绑定的游戏窗口，请先在顶栏绑定客户端")

        self._probe = WindowPixelProbe(self.hwnd)
        self._t0 = time.monotonic()
        self._timeline: list[dict[str, Any]] = []
        self._timeline_lock = threading.Lock()
        self._sample_thread: threading.Thread | None = None

        self.phase = PHASE_IDLE
        self.round = 0
        self.black_now = False
        self._raw_black = False
        self._streak = 0
        self._seek_presses = 0
        self._after_black = PHASE_OPTIMAL
        self._last_color: tuple[int, int, int] | None = None
        self._capture_failures = 0
        global _ACTIVE_TASK
        _ACTIVE_TASK = self

    # ------------------------------------------------------------ calibration
    def _calibrated_avg(self, cal: dict[str, Any] | None) -> float | None:
        """Apply the cached average, scaled if delay_scale was changed."""
        if not cal:
            return None
        try:
            avg = float(cal["avg_sec_per_round"])
            cal_scale = float(cal.get("delay_scale", 1.0)) or 1.0
        except (KeyError, TypeError, ValueError):
            return None
        if avg <= 0:
            return None
        return avg * (self.delay_scale / cal_scale)

    @property
    def _calibration_scaled(self) -> bool:
        if not self._calibration:
            return False
        try:
            cal_scale = float(self._calibration.get("delay_scale", 1.0)) or 1.0
        except (TypeError, ValueError):
            return True
        return abs(cal_scale - self.delay_scale) > 0.01

    def _finish_calibration(self) -> None:
        """Flush the timeline log, then derive the average from that log."""
        self._save_timeline()
        avg, samples = analyze_timeline(TIMELINE_PATH)
        if avg is None:
            self._notify(f"耗时校准样本不足（{samples} 段），再跑 2 轮后重试")
            self._calibration_target = self.round + 2
            return
        save_calibration(avg, samples, self.round, self.delay_scale)
        self._calibration = load_calibration()
        self._avg_sec = self._calibrated_avg(self._calibration)
        self._calibrating = False
        self._notify(
            f"耗时校准完成：实测 {avg:.1f} 秒/轮（{samples} 段样本），已保存供后续复用"
        )
        logger.info(f"shuttle calibration done: avg={avg:.2f}s samples={samples}")

    # ---------------------------------------------------------------- progress
    def get_progress(self) -> dict[str, object]:
        """Return the numbers shown on the 后台挂机 page."""
        elapsed = time.monotonic() - self._t0
        if self._avg_sec is not None:
            avg = self._avg_sec
            if self._calibrating:
                eta_source = "calibrating"
            elif self._calibration_scaled:
                eta_source = "calibrated_scaled"
            else:
                eta_source = "calibrated"
        else:
            avg = SECS_PER_ROUND_OPTIMAL * self.delay_scale
            eta_source = "calibrating" if self._calibrating else "nominal"
        # User-facing rule: ETA = measured seconds/round * requested rounds - elapsed.
        eta_sec = max(0.0, avg * self.max_rounds - elapsed)
        remaining_rounds = max(0, self.max_rounds - self.round)
        net = self.round * (PPLUG_GAIN_PER_ROUND - PPLUG_FEE_PER_ROUND)
        calibration = self._calibration or {}
        return {
            "running": not self.stop_flag.is_set(),
            "phase": self.phase,
            "round": self.round,
            "max_rounds": self.max_rounds,
            "elapsed_sec": round(elapsed, 1),
            "eta_sec": round(eta_sec, 1),
            "avg_sec_per_round": round(avg, 1),
            "eta_source": eta_source,
            "sample_rounds": int(calibration.get("samples", 0) or 0),
            "failed_rounds": self.failed_rounds,
            "calibrating": self._calibrating,
            "calibration_target": self._calibration_target,
            "calibration_at": calibration.get("calibrated_at"),
            "calibration_delay_scale": calibration.get("delay_scale"),
            "remaining_rounds": remaining_rounds,
            "pplug_gain": self.round * PPLUG_GAIN_PER_ROUND,
            "pplug_fee": self.round * PPLUG_FEE_PER_ROUND,
            "pplug_net": net,
            "estimated_pplug": round(self.initial_pplug + net, 1),
            "hwnd": self.hwnd,
            "pid": self.pid,
            "dry_run": self.dry_run,
            "cursor_restores": self.cursor_restores,
        }

    # ------------------------------------------------------------------ utils
    def _event(self, event: str, extra: str = "") -> None:
        entry = {
            "t": round(time.monotonic() - self._t0, 3),
            "event": event,
            "phase": self.phase,
            "round": self.round,
            "color": list(self._last_color) if self._last_color else None,
            "extra": extra,
        }
        with self._timeline_lock:
            self._timeline.append(entry)

    def _notify(self, message: str) -> None:
        """Send a compact progress line to the GUI (pixel edges stay in timeline)."""
        self.log_to_gui(f"后台挂机 {message}")

    def _send(self, name: str, down: bool | None = None, hold: float | None = None) -> None:
        if self.dry_run:
            return
        post_key_bg(self.hwnd, VK[name], down=down, hold=self.hold if hold is None else hold)

    # ---------------------------------------------------------------- sampler
    def _sample_loop(self) -> None:
        next_tick = time.monotonic()
        while not self.stop_flag.is_set():
            color = None
            try:
                color = self._probe.sample()
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug(f"bg pixel capture failed: {exc}")
            if color is None:
                self._capture_failures += 1
                if self._capture_failures >= 50:
                    logger.error("bg pixel capture failed 50 times; game window may be closed")
                    self.stop_flag.set()
                    break
            else:
                self._capture_failures = 0
                self._last_color = color
                candidate = _is_black(color)
                if candidate == self._raw_black:
                    self._streak += 1
                else:
                    self._raw_black = candidate
                    self._streak = 1
                if self._streak >= self.confirm and candidate != self.black_now:
                    self.black_now = candidate
                    self._event("PIXEL_BLACK" if candidate else "PIXEL_COLOR", str(color))
            next_tick += self.period
            sleep = next_tick - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_tick = time.monotonic()

    # ----------------------------------------------------------- state machine
    def _wait_black(self, want: bool) -> bool:
        """Block until the confirmed colour state equals ``want`` or we stop."""
        while not self.stop_flag.is_set():
            if self.black_now == want:
                return True
            # need_stop() also honours the global pause key.
            if self.need_stop():
                return False
            time.sleep(0.01)
        return False

    def _run_optimal(self) -> None:
        self._event("OPTIMAL_START")
        self._notify(f"第 {self.round + 1} 轮开始小游戏序列")
        for label, delay_ms in OPTIMAL_STEPS:
            if self.need_stop():
                return
            if delay_ms:
                time.sleep(delay_ms / 1000.0 * self.delay_scale)
            if label.endswith("_down") or label.endswith("_up"):
                name = label.split("_")[0]
                self._send(name, down=label.endswith("_down"))
                self._event(label)
        self._event("OPTIMAL_END")

    def _recover_failed_round(self) -> bool:
        """The mini-game was lost: match "退出" and click it with one FG borrow.

        Returns True when the click was sent, so the loop can go straight back
        to SEEK_F without waiting for a transition that will never come.
        """
        self.failed_rounds += 1
        self._event("ROUND_FAILED", f"waited>{self.fail_wait_sec}s no ending black")
        self._notify(
            f"第 {self.round + 1} 轮判定失败（{self.fail_wait_sec:.0f} 秒未出现结束转场），尝试退出"
        )
        if not self.recovery_click or self.dry_run:
            self._event("RECOVERY_SKIPPED", "disabled or dry_run")
            return True  # still reset the phase; caller will re-seek
        frame = None
        try:
            frame = self._probe.grab_frame()
        except Exception as exc:
            logger.warning(f"failed to grab frame for recovery: {exc}")
        if frame is None:
            self._event("RECOVERY_NO_FRAME")
            return False
        match = find_exit_button(frame, window_width=frame.shape[1])
        if match is None:
            self._event("RECOVERY_NO_BUTTON", "exit button not found")
            self._notify("未识别到退出按钮，请手动点击退出；任务继续等待")
            return False
        cx, cy, score, _scale = match
        self._event("EXIT_BUTTON_FOUND", f"score={score:.3f} at=({cx},{cy})")
        clicked = click_at_window(self.hwnd, cx, cy, label="exit button")
        self._event("EXIT_CLICKED" if clicked else "EXIT_CLICK_FAILED")
        if clicked:
            self._notify("已临时借用前台点击退出，恢复后台循环")
        return clicked

    def _handle_first_dialogue(self) -> None:
        """Before the first F, dismiss the NPC's initial-choice dialogue.

        If the player never clicked "现在就开始游戏吧", pressing F would pick
        the highlighted "我想了解一下规则" instead. We OCR once and borrow the
        foreground only when that specific option is visible.
        """
        if not self.handle_first_dialogue or self.dry_run:
            self._event("FIRST_DIALOGUE_SKIPPED", "disabled or dry_run")
            return
        frame = None
        try:
            frame = self._probe.grab_frame()
        except Exception as exc:
            logger.warning(f"failed to grab frame for first-dialogue check: {exc}")
        if frame is None:
            self._event("FIRST_DIALOGUE_NO_FRAME")
            return
        hit = find_start_game_option(frame)
        if hit is None:
            self._event("FIRST_DIALOGUE_NONE", "no start-game option visible")
            return  # already past the dialogue; nothing to do
        cx, cy, text = hit
        self._event("FIRST_DIALOGUE_FOUND", f"{text} at=({cx},{cy})")
        clicked = click_at_window(self.hwnd, cx, cy, label="start-game option")
        self._event("FIRST_DIALOGUE_CLICKED" if clicked else "FIRST_DIALOGUE_CLICK_FAILED")
        if clicked:
            self._notify("检测到首次对话，已借前台点击「现在就开始游戏吧」")
            time.sleep(0.8)
        else:
            self._notify("检测到首次对话但点击失败，请手动点「现在就开始游戏吧」")

    def _loop(self) -> None:
        self.phase = PHASE_SEEK
        self._event("START", f"hwnd={self.hwnd} pid={self.pid} scale={self.delay_scale}")
        self._notify("已启动，无限循环；按停止键或页面按钮结束")
        self._handle_first_dialogue()
        if self._calibrating:
            self._notify(
                f"未找到耗时校准，前 {self._calibration_target} 轮用于校准；"
                "完成后 ETA 自动切换为实测单轮耗时"
            )

        while not self.need_stop():
            if self.max_rounds and self.round >= self.max_rounds:
                self._event("MAX_ROUNDS", f"round={self.round}")
                self._completed_normally = True
                break

            if self.phase == PHASE_SEEK:
                if self.black_now:
                    self._event("BLACK_ENTER", f"F_presses={self._seek_presses}")
                    self._after_black = PHASE_OPTIMAL
                    self.phase = PHASE_WAIT_END
                else:
                    self._seek_presses += 1
                    self._send("F", hold=min(self.hold, 0.05))
                    time.sleep(max(0.0, self.seek_interval - min(self.hold, 0.05)))
            elif self.phase == PHASE_WAIT_END:
                if not self.black_now:
                    self._event("BLACK_EXIT", "colour returned")
                    self.phase = self._after_black
                    if self.phase == PHASE_SEEK:
                        self.round += 1
                        self._round_times.append(time.monotonic() - self._t0)
                        self._event("NEXT_ROUND", f"round={self.round}")
                        if self._calibrating and self.round >= self._calibration_target:
                            self._finish_calibration()
                        progress = self.get_progress()
                        self._notify(
                            f"已完成 {self.round}/{self.max_rounds} 轮 · "
                            f"净赚 {progress['pplug_net']} 噗灵 · "
                            f"剩余约 {int(progress['eta_sec'] // 60)}分{int(progress['eta_sec'] % 60)}秒"
                        )
                else:
                    time.sleep(0.02)
            elif self.phase == PHASE_OPTIMAL:
                self._run_optimal()
                if self.need_stop():
                    break
                self.phase = PHASE_WAIT_NEXT
                self._wait_next_since = time.monotonic()
                self._event("WAIT_NEXT_BLACK")
            elif self.phase == PHASE_WAIT_NEXT:
                if self.black_now:
                    self._event("NEXT_BLACK_ENTER", "mini-game ended")
                    self._after_black = PHASE_SEEK
                    self.phase = PHASE_WAIT_END
                    self._wait_next_since = None
                else:
                    waited = time.monotonic() - (self._wait_next_since or time.monotonic())
                    if waited >= self.fail_wait_sec:
                        recovered = self._recover_failed_round()
                        self._wait_next_since = None
                        if recovered:
                            # Exit returns to the mini-game entry screen: start
                            # seeking F again, but do NOT count this as a round.
                            self.phase = PHASE_SEEK
                            time.sleep(0.8)
                        else:
                            # Keep waiting; user may click 退出 manually.
                            self._wait_next_since = time.monotonic()
                    else:
                        time.sleep(0.02)
            else:
                time.sleep(0.05)

    def log_to_gui(self, msg, *args, **kwargs) -> None:
        """Never let a GUI notification failure abort the background loop."""
        try:
            super().log_to_gui(msg, *args, **kwargs)
        except Exception as exc:  # e.g. no running event loop in standalone tests
            logger.debug(f"bg task GUI notify skipped: {exc}")
            logger.info(msg)

    # ------------------------------------------------------------- task steps
    @register_step("后台挂机：穿梭大冒险")
    def run_loop(self):
        self._start_cursor_guard()
        self._sample_thread = threading.Thread(
            target=self._sample_loop, name="bg-pixel-sampler", daemon=True
        )
        self._sample_thread.start()
        self._loop()
        return None

    def _start_cursor_guard(self) -> None:
        """Undo the mini-game's one-per-round cursor teleport (see bg_cursor_guard)."""
        if not self.cursor_guard_enabled or self.dry_run:
            self._event("CURSOR_GUARD_SKIPPED", "disabled or dry_run")
            return
        try:
            guard = CursorGuard(self.hwnd, self._on_cursor_restore)
        except Exception as exc:  # window gone / client rect unavailable
            logger.warning(f"光标守卫启动失败: {exc}")
            self._event("CURSOR_GUARD_FAILED", str(exc))
            return
        guard.start()
        self._cursor_guard = guard
        self._event("CURSOR_GUARD", f"center={guard.center}")
        self._notify(
            f"光标记卫已开启（视口中心 {guard.center[0]},{guard.center[1]}，跳变即回正）"
        )

    def _on_cursor_restore(self, back: tuple[int, int], jumped: tuple[int, int]) -> None:
        self.cursor_restores += 1
        self._event("CURSOR_RESTORED", f"{jumped}->{back}")

    # ------------------------------------------------------------- ending
    def _run_ending_actions(self) -> None:
        """Q script's post-loop options. Only runs on a normal completion."""
        import subprocess

        import win32con
        import win32gui

        if self.in_game_action in {"bag", "map"}:
            vk = 0x42 if self.in_game_action == "bag" else 0x4D  # B / M
            time.sleep(0.5)
            self._send_key_vk(vk)
            self._event("IN_GAME_ACTION", self.in_game_action)
            time.sleep(0.5)

        if self.ending_action == "minimize":
            win32gui.ShowWindow(self.hwnd, win32con.SW_MINIMIZE)
            self._event("ENDING", "minimize")
        elif self.ending_action == "close_game":
            win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
            self._event("ENDING", "close_game")
        elif self.ending_action == "shutdown":
            if self.allow_shutdown:
                self._notify("60 秒后关机，如需取消请在 CMD 执行 shutdown /a")
                self._event("ENDING", "shutdown(60s)")
                subprocess.run(["shutdown", "/s", "/t", "60"], check=False)
            else:
                self._notify("已选择关机，但未确认；未执行关机")
                self._event("ENDING", "shutdown skipped (not confirmed)")
        elif self.ending_action != "none":
            self._event("ENDING", f"unknown action: {self.ending_action}")

    def _send_key_vk(self, vk: int) -> None:
        if not self.dry_run:
            post_key_bg(self.hwnd, vk, down=None, hold=self.hold)

    # ------------------------------------------------------------- lifecycle
    def handle_finally(self) -> None:
        """Release GDI resources and save the timeline.

        Deliberately does NOT call ``back_to_page_main()``: that would send
        foreground keys and defeat the purpose of this task.
        """
        global _ACTIVE_TASK
        self.stop_flag.set()
        if self._cursor_guard:
            self._cursor_guard.stop()
            self._cursor_guard.join(timeout=1.0)
            self._cursor_guard = None
        if self._sample_thread and self._sample_thread.is_alive():
            self._sample_thread.join(timeout=2.0)
        self._probe.close()
        if self._completed_normally:
            try:
                from whimbox.common.sound import play_game_finish_sound

                play_game_finish_sound()
            except Exception as exc:  # sound is best-effort only
                logger.debug(f"completion sound skipped: {exc}")
            try:
                self._run_ending_actions()
            except Exception as exc:
                logger.warning(f"ending action failed: {exc}")
        self._event("STOP")
        self._save_timeline()
        if _ACTIVE_TASK is self:
            _ACTIVE_TASK = None

    def _save_timeline(self) -> None:
        try:
            os.makedirs(_LOG_DIR, exist_ok=True)
            path = os.path.join(_LOG_DIR, "shuttle_adventure_timeline.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "hwnd": self.hwnd,
                        "pid": self.pid,
                        "dry_run": self.dry_run,
                        "hz": round(1 / self.period, 1),
                        "seek_interval": self.seek_interval,
                        "delay_scale": self.delay_scale,
                        "max_rounds": self.max_rounds,
                        "rounds": self.round,
                        "progress": self.get_progress(),
                        "ending_action": self.ending_action,
                        "in_game_action": self.in_game_action,
                        "timeline": self._timeline,
                    },
                    fh,
                    indent=2,
                    ensure_ascii=False,
                )
            logger.info(f"shuttle adventure timeline saved: {path} ({len(self._timeline)} events)")
        except Exception as exc:  # pragma: no cover - logging must not break the task
            logger.warning(f"failed to save shuttle adventure timeline: {exc}")

    def get_state_msg(self) -> str:
        return f"后台挂机 {self.phase} / 已完成 {self.round} 轮"

    def task_stop(self, message=None, data=None) -> None:
        self.phase = PHASE_IDLE
        super().task_stop(
            message=message or f"后台挂机已停止（完成 {self.round} 轮）",
            data=data,
        )


if __name__ == "__main__":
    task = ShuttleAdventureTask(session_id="debug", dry_run=True)
    task.task_run()
