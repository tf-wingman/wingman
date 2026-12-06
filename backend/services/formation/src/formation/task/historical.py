"""Reconstruct an inclusive Task revision from immutable entries, without later outcomes."""

from copy import deepcopy

from wingman_wire.errors import ApiError


async def reconstruct(connection, current, entries, sequence):
    if not entries or entries[-1]["sequence"] != sequence:
        raise ApiError(422, "unknown_task_sequence", "Select a committed Task sequence")
    result = deepcopy(current)
    result.update(
        sequence=sequence,
        effective_payload=deepcopy(current["original_payload"]),
        pause=None,
        stop=None,
        prior_phase=None,
        successor_id=None,
        dispatch_state=None,
    )
    pause_phase, stop_entry = None, None
    for entry in entries:
        kind, status = entry["kind"], entry["to_status"]
        result["status"] = status
        if kind == "scope_amendment":
            result["effective_payload"].update(entry["amendment"])
        if kind == "paused":
            pause_phase = entry["from_status"]
            result["pause"] = {
                "entry_id": entry["id"],
                "role": entry["role"],
                "reason": entry["payload"]["comment"],
                "at": entry["at"],
            }
            result["dispatch_state"] = None
        elif kind == "started":
            result["pause"], pause_phase = None, None
            result["dispatch_state"] = "started"
        elif kind in ("created", "submitted", "findings_submitted", "fix_submitted"):
            result["dispatch_state"] = "pending"
        elif kind == "resumed":
            stop_entry = None
            result["dispatch_state"] = "pending" if entry["role"] else None
        elif kind in ("stopped", "cancelled"):
            # Cancelling an existing stop retains its request and actual-stop evidence.
            if kind == "stopped" or stop_entry is None:
                stop_entry = entry["id"]
            result["dispatch_state"] = None
        elif kind in ("done", "failed", "provider_safety_stop"):
            result["pause"], pause_phase = None, None
            result["dispatch_state"] = None
    result["active_role"] = {"in_progress": "assignee", "testing": "tester", "fixing": "fixer"}.get(
        result["status"]
    )
    result["prior_phase"] = pause_phase
    if stop_entry:
        row = await (
            await connection.execute(
                "SELECT s.id,s.requested_at,s.stopped_at,s.cutoff_at,p.code AS prior_phase,"
                "e.payload,a.code AS actor_kind,e.actor_agent_id FROM formation.task_stop s "
                "JOIN formation.task_entry e ON e.id=s.entry_id "
                "JOIN formation.actor_kind a ON a.id=e.actor_kind_id "
                "JOIN formation.task_status p ON p.id=s.prior_status_id WHERE s.entry_id=%s",
                (stop_entry,),
            )
        ).fetchone()
        if row:
            # Confirmation is an independently timestamped observation, not a Task appendage.
            stopped_at = row["stopped_at"]
            if stopped_at and stopped_at > entries[-1]["at"]:
                stopped_at = None
            result["prior_phase"] = row["prior_phase"]
            result["stop"] = {
                "id": str(row["id"]),
                "entry_id": stop_entry,
                "state": "confirmed" if stopped_at else "pending",
                "reason": row["payload"]["comment"],
                "issuer": {"kind": row["actor_kind"], "id": row["actor_agent_id"]},
                "requested_at": row["requested_at"],
                "stopped_at": stopped_at,
                "cutoff_at": row["cutoff_at"],
            }
    successor = await (
        await connection.execute(
            "SELECT r.successor_task_id FROM formation.task_replacement r "
            "JOIN formation.task_entry e ON e.task_id=r.old_task_id AND e.kind_id=19 "
            "WHERE r.old_task_id=%s AND e.sequence<=%s",
            (current["id"], sequence),
        )
    ).fetchone()
    if successor:
        result["successor_id"] = str(successor["successor_task_id"])
    return result
