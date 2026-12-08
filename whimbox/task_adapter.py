from typing import Any, Dict, Optional, Type

from whimbox.common.cvars import current_run_id, current_session_id, current_stop_flag
from whimbox.common.task_resolution import ResolutionSafetyError
from whimbox.task.task_template import STATE_TYPE_FAILED, TaskResult, TaskTemplate


class TaskAdapter:
    @staticmethod
    def run(
        task_cls: Type[TaskTemplate],
        session_id: str,
        input_data: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        context = context or {}
        stop_event = context.get("stop_event")

        resolved_session_id = session_id or "default"
        task = task_cls(session_id=resolved_session_id, **input_data)
        if stop_event is not None:
            task.stop_flag = stop_event
            current_stop_flag.set(stop_event)

        current_session_id.set(resolved_session_id)
        run_id = context.get("run_id")
        if isinstance(run_id, str):
            current_run_id.set(run_id)
        else:
            current_run_id.set("")

        try:
            result = task.task_run()
        except ResolutionSafetyError as exc:
            return TaskResult(STATE_TYPE_FAILED, str(exc)).to_dict()
        if isinstance(result, TaskResult):
            return result.to_dict()
        if hasattr(result, "to_dict"):
            return result.to_dict()
        return {"status": "success", "message": str(result), "session_id": resolved_session_id}
