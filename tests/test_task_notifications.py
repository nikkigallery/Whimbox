import unittest
from unittest.mock import Mock, patch

from whimbox import rpc_server as rpc


class TaskNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def run_case(self, result, *, ui="game_overlay", stopped=False, quit_app=False, tool_id="nikki.test"):
        manager = type(rpc.task_manager)()
        task = manager.create("session", tool_id)
        registry = Mock()
        registry.get_tool_metadata.return_value = {"ui_behavior": ui, "name": "自定义流程"}
        events = []
        def invoke(_tool, _session, _input, ctx):
            if stopped:
                ctx["stop_event"].set()
            if quit_app:
                ctx["defer_finish_actions"]({"quit_app": True})
            if isinstance(result, Exception):
                raise result
            return result
        registry.invoke.side_effect = invoke
        with (patch.object(rpc, "task_manager", manager),
              patch.object(rpc, "get_registry", return_value=registry),
              patch.object(rpc, "_notify", side_effect=lambda kind, _: events.append(kind)),
              patch.object(rpc, "send_notification", side_effect=lambda *a, **kw: events.append("toast")) as toast):
            await rpc._run_registered_task(task, session_id="session", tool_id=task.tool_id, input_data={})
        return toast, events

    async def test_success_failure_and_exception_send_once(self):
        for result, title in [({"status": "success"}, "任务完成"), ({"status": "failed", "message": "失败步骤"}, "任务失败"),
                              (ValueError("测试异常"), "任务失败")]:
            toast, _ = await self.run_case(result)
            toast.assert_called_once()
            self.assertIn(title, toast.call_args.args[0])
            self.assertTrue(toast.call_args.args[1])

    async def test_cancelled_and_silent_do_not_notify(self):
        for result, opts in [({"status": "stop"}, {}), ({"status": "success"}, {"stopped": True}),
                             ({"status": "success"}, {"ui": "silent"})]:
            toast, _ = await self.run_case(result, **opts)
            toast.assert_not_called()

    async def test_notify_before_quit(self):
        toast, events = await self.run_case({"status": "success"}, quit_app=True)
        self.assertFalse(toast.call_args.kwargs["threaded"])
        self.assertLess(events.index("toast"), events.index("event.app.finish_actions"))

    async def test_failure_before_uid_detection_does_not_change_account_history(self):
        toast, events = await self.run_case(RuntimeError("启动失败"), tool_id="nikki.all_in_one")
        self.assertNotIn("event.dashboard.changed", events)
        toast.assert_called_once()

    def test_windows_notification_needs_no_application_setting(self):
        from whimbox.common.notification import WindowsNotifier
        notifier = object.__new__(WindowsNotifier)
        notifier.toaster = Mock()
        notifier.send_notification("任务失败", "请切换为窗口模式", threaded=False)
        notifier.toaster.show_toast.assert_called_once()
