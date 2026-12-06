"""Each queued review or fix carries frozen requirements and exact immutable source entries."""

from psycopg.types.json import Jsonb
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch, FrozenScope, Handoff, HistoryEntry

from formation.task.lifecycle import ROLE_ID

ENTRY_SQL = (
    "SELECT e.*,k.code AS kind,a.code AS actor_kind,r.code AS role "
    "FROM formation.task_entry e JOIN formation.task_entry_kind k ON k.id=e.kind_id "
    "JOIN formation.actor_kind a ON a.id=e.actor_kind_id "
    "LEFT JOIN formation.worker_role r ON r.id=e.role_id "
)


def wire(row):
    return HistoryEntry(
        id=row["id"],
        sequence=row["sequence"],
        kind=row["kind"],
        actor={"kind": row["actor_kind"], "id": row["actor_agent_id"]},
        role=row["role"],
        payload=row["payload"],
        links=row["links"],
        amendment=row["amendment"],
    )


async def entry(connection, task_id, entry_id):
    row = await (
        await connection.execute(ENTRY_SQL + "WHERE e.task_id=%s AND e.id=%s", (task_id, entry_id))
    ).fetchone()
    if not row:
        raise ApiError(409, "invalid_handoff", "A handoff source does not belong to this Task")
    return wire(row)


async def enqueue(connection, task_id, source_entry_id, role):
    task = await (
        await connection.execute("SELECT * FROM formation.task WHERE id=%s", (task_id,))
    ).fetchone()
    source = await entry(connection, task_id, source_entry_id)
    frozen = await entry(connection, task_id, task["frozen_scope_entry_id"])
    findings, fix = None, None
    if role == "fixer":
        findings = source
        submission = await entry(connection, task_id, source.links["evaluated_submission_id"])
    elif source.kind == "submitted":
        submission = source
    else:
        fix = source
        findings = await entry(connection, task_id, source.links["findings_entry_id"])
        submission = await entry(connection, task_id, findings.links["evaluated_submission_id"])
    rows = await (
        await connection.execute(
            ENTRY_SQL + "WHERE e.task_id=%s AND e.sequence>%s AND e.sequence<%s "
            "AND e.kind_id IN (11,12,13,14,15,16) ORDER BY e.sequence",
            (task_id, frozen.sequence, source.sequence),
        )
    ).fetchall()
    handoff = Handoff(
        frozen_scope=FrozenScope(
            entry_id=frozen.id, sequence=frozen.sequence, payload=task["frozen_scope"]
        ),
        submission=submission,
        findings=findings,
        fix=fix,
        intervening_entries=[wire(row) for row in rows],
    )
    recipient = await (
        await connection.execute(
            "SELECT b.agent_id,b.node_id FROM formation.task_role r "
            "JOIN formation.worker_binding b ON b.id=r.worker_binding_id "
            "WHERE r.task_id=%s AND r.role_id=%s",
            (task_id, ROLE_ID[role]),
        )
    ).fetchone()
    dispatch_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())["id"]
    dispatch = Dispatch(
        type="dispatch",
        dispatch_id=dispatch_id,
        operation="start",
        task_id=task_id,
        agent_id=recipient["agent_id"],
        role=role,
        source_entry_id=source.id,
        source_sequence=source.sequence,
        payload=source.payload,
        handoff=handoff,
    )
    await connection.execute(
        "INSERT INTO formation.dispatch "
        "(id,task_id,agent_id,node_id,role_id,source_entry_id,body) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            dispatch_id,
            task_id,
            recipient["agent_id"],
            recipient["node_id"],
            ROLE_ID[role],
            source.id,
            Jsonb(dispatch.model_dump(mode="json")),
        ),
    )
    await connection.execute(
        "UPDATE formation.task SET active_dispatch_id=%s WHERE id=%s", (dispatch_id, task_id)
    )
    return dispatch_id


async def continue_turn(
    connection, previous, source_entry_id, source_sequence, *, operation="resume", payload=None
):
    rows = await (
        await connection.execute(
            ENTRY_SQL + "WHERE e.task_id=%s AND e.sequence>%s ORDER BY e.sequence",
            (previous.task_id, previous.source_sequence),
        )
    ).fetchall()
    dispatch_id = (await (await connection.execute("SELECT uuidv7() AS id")).fetchone())["id"]
    frame = previous.model_copy(
        update={
            "dispatch_id": dispatch_id,
            "operation": operation,
            "source_entry_id": source_entry_id,
            "source_sequence": source_sequence,
            "history": [*previous.history, *[wire(row) for row in rows]],
            "payload": payload if payload is not None else previous.payload,
        }
    )
    node = await (
        await connection.execute(
            "SELECT node_id FROM formation.worker_binding WHERE task_id=%s AND agent_id=%s",
            (previous.task_id, previous.agent_id),
        )
    ).fetchone()
    await connection.execute(
        "INSERT INTO formation.dispatch "
        "(id,task_id,agent_id,node_id,role_id,source_entry_id,body) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            dispatch_id,
            previous.task_id,
            previous.agent_id,
            node["node_id"],
            ROLE_ID[previous.role],
            source_entry_id,
            Jsonb(frame.model_dump(mode="json")),
        ),
    )
    return dispatch_id
