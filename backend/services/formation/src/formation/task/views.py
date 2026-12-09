"""Task projections keep permanent assignment labels and the original accepted payload."""

from wingman_wire.errors import ApiError

from formation.task.historical import reconstruct


async def detail(connection, task_id, sequence=None):
    task = await (
        await connection.execute(
            "SELECT t.*,p.name AS project_name,s.code AS status,d.code AS dispatch_state,"
            "r.code AS active_role,ps.code AS paused_phase,"
            "pe.payload AS pause_payload,pe.at AS paused_at,pr.code AS paused_role,"
            "u.entry_id AS stop_entry_id,u.requested_at,u.stopped_at,u.cutoff_at,"
            "us.code AS stop_prior_phase,ss.code AS stop_state,ue.payload AS stop_payload,"
            "ua.code AS stop_actor_kind,ue.actor_agent_id AS stop_actor_id "
            "FROM formation.task t JOIN formation.project p ON p.id=t.project_id "
            "JOIN formation.task_status s ON s.id=t.status_id "
            "LEFT JOIN formation.dispatch x ON x.id=t.active_dispatch_id "
            "LEFT JOIN formation.dispatch_state d ON d.id=x.state_id "
            "LEFT JOIN formation.worker_role r ON r.id=x.role_id "
            "LEFT JOIN formation.task_status ps ON ps.id=t.paused_status_id "
            "LEFT JOIN formation.task_entry pe ON pe.id=t.pause_entry_id "
            "LEFT JOIN formation.worker_role pr ON pr.id=pe.role_id "
            "LEFT JOIN formation.task_stop u ON u.id=t.current_stop_id "
            "LEFT JOIN formation.task_entry ue ON ue.id=u.entry_id "
            "LEFT JOIN formation.actor_kind ua ON ua.id=ue.actor_kind_id "
            "LEFT JOIN formation.task_status us ON us.id=u.prior_status_id "
            "LEFT JOIN formation.stop_state ss ON ss.id=u.state_id WHERE t.id=%s",
            (task_id,),
        )
    ).fetchone()
    if not task:
        raise ApiError(404, "unknown_task", "Task ID is unknown")
    assignments = await (
        await connection.execute(
            "SELECT r.code,b.agent_id,b.agent_label,b.node_id,b.node_label "
            "FROM formation.task_role a JOIN formation.worker_role r ON r.id=a.role_id "
            "JOIN formation.worker_binding b ON b.id=a.worker_binding_id WHERE a.task_id=%s",
            (task_id,),
        )
    ).fetchall()
    roles = {"creator": None, "assignee": None, "tester": None, "fixer": None}
    for row in assignments:
        roles[row["code"]] = {
            "agent": {"id": str(row["agent_id"]), "label": row["agent_label"]},
            "node": {"id": str(row["node_id"]), "label": row["node_label"]},
        }
    creator = await (
        await connection.execute(
            "SELECT a.id,a.label,a.node_id,n.ssh_user,n.identity_host "
            "FROM hangar.formation_instance a JOIN hangar.formation_node n ON n.id=a.node_id "
            "WHERE a.id=%s",
            (task["creator_id"],),
        )
    ).fetchone()
    roles["creator"] = {
        "agent": {"id": str(creator["id"]), "label": creator["label"]},
        "node": {
            "id": str(creator["node_id"]),
            "label": f"{creator['ssh_user']}@{creator['identity_host']}",
        },
    }
    related = await (
        await connection.execute(
            "SELECT related_task_id FROM formation.related_task_in_task "
            "WHERE task_id=%s ORDER BY position",
            (task_id,),
        )
    ).fetchall()
    successor = await (
        await connection.execute(
            "SELECT successor_task_id FROM formation.task_replacement WHERE old_task_id=%s",
            (task_id,),
        )
    ).fetchone()
    result = {
        "id": str(task_id),
        "project": {"id": str(task["project_id"]), "label": task["project_name"]},
        "sequence": task["latest_sequence"],
        "original_payload": task["original_payload"],
        "effective_payload": task["effective_payload"],
        "roles": roles,
        "status": task["status"],
        "active_role": task["active_role"] if task["status_id"] in (2, 4, 6) else None,
        "prior_phase": task["stop_prior_phase"] or task["paused_phase"],
        "pause": {
            "entry_id": str(task["pause_entry_id"]),
            "role": task["paused_role"],
            "reason": task["pause_payload"]["comment"],
            "at": task["paused_at"],
        }
        if task["pause_entry_id"]
        else None,
        "stop": {
            "id": str(task["current_stop_id"]),
            "entry_id": str(task["stop_entry_id"]),
            "state": task["stop_state"],
            "reason": task["stop_payload"]["comment"],
            "issuer": {
                "kind": task["stop_actor_kind"],
                "id": str(task["stop_actor_id"]) if task["stop_actor_id"] else None,
            },
            "requested_at": task["requested_at"],
            "stopped_at": task["stopped_at"],
            "cutoff_at": task["cutoff_at"],
        }
        if task["current_stop_id"]
        else None,
        "related_task_ids": [str(row["related_task_id"]) for row in related],
        "successor_id": str(successor["successor_task_id"]) if successor else None,
        "dispatch_state": task["dispatch_state"],
    }
    if sequence is not None:
        entries = await history(connection, task_id, sequence)
        return await reconstruct(connection, result, entries, sequence)
    return result


async def latest_sequence(connection, task_id):
    task = await (
        await connection.execute(
            "SELECT latest_sequence FROM formation.task WHERE id=%s", (task_id,)
        )
    ).fetchone()
    if not task:
        raise ApiError(404, "unknown_task", "Task ID is unknown")
    return task["latest_sequence"]


async def history(connection, task_id, sequence=None):
    latest = await latest_sequence(connection, task_id)
    if sequence is not None and sequence > latest:
        raise ApiError(422, "unknown_task_sequence", "Select a committed Task sequence")
    rows = await (
        await connection.execute(
            "SELECT e.*,k.code AS kind,a.code AS actor_kind,r.code AS role,f.code AS from_status,"
            "s.code AS to_status FROM formation.task_entry e "
            "JOIN formation.task_entry_kind k ON k.id=e.kind_id "
            "JOIN formation.actor_kind a ON a.id=e.actor_kind_id "
            "LEFT JOIN formation.worker_role r ON r.id=e.role_id "
            "LEFT JOIN formation.task_status f ON f.id=e.from_status_id "
            "JOIN formation.task_status s ON s.id=e.to_status_id "
            "WHERE e.task_id=%s AND (%s::bigint IS NULL OR e.sequence<=%s) ORDER BY e.sequence",
            (task_id, sequence, sequence),
        )
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "sequence": row["sequence"],
            "at": row["at"],
            "actor": {
                "kind": row["actor_kind"],
                "id": str(row["actor_agent_id"]) if row["actor_agent_id"] else None,
            },
            "role": row["role"],
            "kind": row["kind"],
            "payload": row["payload"],
            "from_status": row["from_status"],
            "to_status": row["to_status"],
            "links": row["links"],
            "amendment": row["amendment"],
            "conversation_ref": {
                "conversation_id": str(row["conversation_id"]),
                "entry_id": str(row["conversation_entry_id"]),
            }
            if row["conversation_id"]
            else None,
        }
        for row in rows
    ]
