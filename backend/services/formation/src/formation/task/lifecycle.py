"""Ordinary Task outcomes are serial and belong to the role in the current execution."""

from dataclasses import dataclass

from wingman_wire.errors import ApiError
from wingman_wire.protocol import Role

ROLE_ID = {"assignee": 1, "tester": 2, "fixer": 3}
WORKING_STATUS = {"assignee": 2, "tester": 4, "fixer": 6}


@dataclass(frozen=True)
class Transition:
    status_id: int
    next_role: Role | None = None
    freeze_scope: bool = False


def decide(task, active, request):
    role = request.role
    if request.kind == "provider_safety_stop":
        current = task["active_dispatch_id"] == request.start_dispatch_id
        stopped = (
            task["status_id"] == 12 and task.get("stop_dispatch_id") == request.start_dispatch_id
        )
        if (
            task["status_id"] not in (9, 10, 11, 13)
            and active["role_id"] == ROLE_ID[role]
            and (current or stopped)
        ):
            return Transition(11)
        raise ApiError(409, "execution_mismatch", "Safety stop does not belong to current work")
    if (
        task["active_dispatch_id"] != request.start_dispatch_id
        or active["state_id"] != 3
        or active["role_id"] != ROLE_ID[role]
        or task["status_id"] != WORKING_STATUS[role]
    ):
        raise ApiError(
            409,
            "execution_mismatch",
            "Outcome does not belong to the current working role and execution",
        )
    kind, tested = request.kind, task["testing_required"]
    if kind == "paused":
        return Transition(8)
    if kind == "failed" and role in ("assignee", "fixer"):
        return Transition(10)
    if kind == "done" and role == "assignee" and not tested:
        return Transition(9)
    if kind == "submitted" and role == "assignee" and tested:
        return Transition(3, "tester", True)
    if role == "tester" and kind in ("done", "findings_submitted") and tested:
        if (
            task["current_submission_id"] is None
            or request.links.get("evaluated_submission_id") != task["current_submission_id"]
        ):
            raise ApiError(
                409, "evaluation_mismatch", "Identify the submission delivered for this check"
            )
        if not request.payload.comment.strip():
            raise ApiError(422, "test_result_required", "Record the test result with the verdict")
        return Transition(9) if kind == "done" else Transition(5, "fixer")
    if kind == "fix_submitted" and role == "fixer" and tested:
        if (
            task["current_findings_id"] is None
            or request.links.get("findings_entry_id") != task["current_findings_id"]
        ):
            raise ApiError(
                409, "findings_mismatch", "Identify the findings addressed by this correction"
            )
        return Transition(7, "tester")
    if kind == "done" and role == "assignee" and tested:
        raise ApiError(409, "testing_required", "The Assignee must submit this work to its Tester")
    raise ApiError(
        409, "invalid_outcome", "This outcome is not an exit from the current working phase"
    )
