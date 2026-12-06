"""Freeze task cards, assignment facts and completion dates once for board/report readers."""

import base64
import binascii
import json
from datetime import datetime
from uuid import UUID

from wingman_wire.database import fingerprint
from wingman_wire.errors import ApiError
from wingman_wire.paging import Snapshots

from formation.task.read_models import LANES, TaskCard

PURPOSE = {"collection": "formation_task_catalog"}


async def capture(database, connection, snapshot_id=None):
    snapshots = Snapshots(database)
    if snapshot_id:
        record = await snapshots.load(connection, snapshot_id)
        if record["query_hash"] != fingerprint(PURPOSE):
            raise ApiError(422, "snapshot_query_mismatch", "Select a Task board or report snapshot")
        return record
    rows = await (
        await connection.execute(
            "SELECT t.id,t.effective_payload->>'title' AS title,"
            "jsonb_build_object('id',p.id,'label',p.name) AS project,s.code AS status,"
            "CASE WHEN t.status_id IN (2,4,6) THEN r.code END AS active_role,"
            "CASE WHEN t.status_id IN (2,4,6) THEN "
            "jsonb_build_object('id',d.agent_id,'label',b.agent_label) END AS active_agent,"
            "COALESCE(us.code,ps.code) AS prior_phase,t.updated_at AS last_change_at,"
            "t.created_at,t.first_done_at,"
            "(SELECT jsonb_agg(value ORDER BY value->>'role') FROM ("
            "SELECT jsonb_build_object('role',wr.code,'agent',"
            "jsonb_build_object('id',wb.agent_id,'label',wb.agent_label),"
            "'node',jsonb_build_object('id',wb.node_id,'label',wb.node_label)) AS value "
            "FROM formation.task_role tr JOIN formation.worker_role wr ON wr.id=tr.role_id "
            "JOIN formation.worker_binding wb ON wb.id=tr.worker_binding_id "
            "WHERE tr.task_id=t.id UNION ALL SELECT jsonb_build_object('role','creator',"
            "'agent',jsonb_build_object('id',t.creator_id,'label',creator.label),"
            "'node',CASE WHEN cn.id IS NOT NULL THEN "
            "jsonb_build_object('id',cn.id,'label',cn.ssh_user||'@'||cn.identity_host) END)"
            ") assignments) AS assignments "
            "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
            "JOIN formation.task_status s ON s.id=t.status_id "
            "LEFT JOIN formation.dispatch d ON d.id=t.active_dispatch_id "
            "LEFT JOIN formation.worker_role r ON r.id=d.role_id "
            "LEFT JOIN formation.worker_binding b ON b.task_id=t.id AND b.agent_id=d.agent_id "
            "LEFT JOIN formation.task_status ps ON ps.id=t.paused_status_id "
            "LEFT JOIN formation.task_stop u ON u.id=t.current_stop_id "
            "LEFT JOIN formation.task_status us ON us.id=u.prior_status_id "
            "LEFT JOIN hangar.formation_instance creator ON creator.id=t.creator_id "
            "LEFT JOIN hangar.formation_node cn ON cn.id=creator.node_id "
            "ORDER BY t.updated_at DESC,t.id DESC"
        )
    ).fetchall()
    projects = await (
        await connection.execute("SELECT id,name AS label FROM formation.project ORDER BY name,id")
    ).fetchall()
    return await snapshots.create(connection, PURPOSE, rows, context={"projects": projects})


def matches(row, filters):
    if filters.get("project_id") and str(row["project"]["id"]) != str(filters["project_id"]):
        return False
    if filters.get("status") and row["status"] != filters["status"]:
        return False
    if filters.get("lane"):
        statuses = next(statuses for code, _, statuses in LANES if code == filters["lane"])
        if row["status"] not in statuses:
            return False
    for field, lower, upper in (
        ("last_change_at", "updated_from", "updated_until"),
        ("first_done_at", "done_from", "done_until"),
    ):
        value = row[field]
        value = datetime.fromisoformat(value) if isinstance(value, str) else value
        for key, is_lower in ((lower, True), (upper, False)):
            boundary = filters.get(key)
            if boundary is None:
                continue
            boundary = datetime.fromisoformat(boundary) if isinstance(boundary, str) else boundary
            if value is None or (value < boundary if is_lower else value >= boundary):
                return False
    if any(filters.get(key) for key in ("participant_id", "role", "node_id")):
        # All three predicates must refer to one assignment, never different roles on a Task.
        return any(
            (not filters.get("role") or assignment["role"] == filters["role"])
            and (
                not filters.get("participant_id")
                or str(assignment["agent"]["id"]) == str(filters["participant_id"])
            )
            and (
                not filters.get("node_id")
                or (
                    assignment["node"] is not None
                    and str(assignment["node"]["id"]) == str(filters["node_id"])
                )
            )
            for assignment in row["assignments"]
        )
    return True


def filtered(record, filters):
    return [row for row in record["rows"] if matches(row, filters)]


def encode_cursor(snapshot_id, filters, offset):
    return base64.urlsafe_b64encode(
        json.dumps(
            {
                "snapshot": str(snapshot_id),
                "query": fingerprint(filters),
                "offset": offset,
            }
        ).encode()
    ).decode()


def decode_cursor(cursor, filters, snapshot_id=None):
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        record_id, offset = UUID(decoded["snapshot"]), decoded["offset"]
        if type(offset) is not int or offset < 0:
            raise ValueError("Invalid offset")
        query_hash = decoded["query"]
    except (ValueError, KeyError, TypeError, binascii.Error) as error:
        raise ApiError(422, "invalid_cursor", "Invalid Task page cursor") from error
    if query_hash != fingerprint(filters) or (snapshot_id and record_id != snapshot_id):
        raise ApiError(422, "cursor_query_mismatch", "Cursor belongs to different filters")
    return record_id, offset


def page(record, filters, *, limit, offset=0):
    rows = filtered(record, filters)
    end = offset + limit
    return {
        "items": [
            TaskCard.model_validate({key: row[key] for key in TaskCard.model_fields})
            for row in rows[offset:end]
        ],
        "next_cursor": encode_cursor(record["id"], filters, end) if end < len(rows) else None,
        "as_of": record["as_of"],
        "snapshot": record["id"],
    }
