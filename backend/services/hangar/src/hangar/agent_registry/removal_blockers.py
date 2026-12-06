"""Inspect Hangar-owned execution and delivery before retiring an idle node Coordinator."""

from wingman_wire.errors import ApiError


async def local_blockers(connection, node_id):
    node = await (
        await connection.execute("SELECT id,role_id FROM hangar.node WHERE id=%s", (node_id,))
    ).fetchone()
    if not node:
        raise ApiError(404, "unknown_node", "Node ID is unknown")
    result = (
        [{"kind": "main", "id": str(node_id), "label": "Main node"}] if node["role_id"] == 1 else []
    )
    instances = await (
        await connection.execute(
            "SELECT id,label,base_group_id FROM hangar.agent_instance "
            "WHERE node_id=%s AND ended_at IS NULL "
            "AND (base_group_id<>2 OR status_id<>2) ORDER BY id",
            (node_id,),
        )
    ).fetchall()
    result.extend(
        {
            "kind": "coordinator" if instance["base_group_id"] == 2 else "instance",
            "id": str(instance["id"]),
            "label": instance["label"],
        }
        for instance in instances
    )
    for kind, query in [
        (
            "chat_output",
            "SELECT m.id,a.label FROM hangar.outgoing_message m "
            "JOIN hangar.agent_instance a ON a.id=m.instance_id "
            "WHERE a.node_id=%s AND m.state_id IN (1,2,4) ORDER BY m.created_at,m.id",
        ),
        (
            "chat_message",
            "SELECT m.id,a.label FROM hangar.inbound_message m "
            "JOIN hangar.inbound_delivery d ON d.message_id=m.id "
            "JOIN hangar.agent_instance a ON a.id=m.instance_id "
            "WHERE a.node_id=%s AND d.state_id<>3 ORDER BY m.arrival_sequence",
        ),
        (
            "turn",
            "SELECT t.request_id AS id,a.label FROM hangar.thread_turn t "
            "JOIN hangar.agent_instance a ON a.id=t.instance_id "
            "WHERE a.node_id=%s AND t.state_id IN (1,2,4) ORDER BY t.created_at,t.id",
        ),
        (
            "delivery",
            "SELECT d.dispatch_id AS id,a.label FROM hangar.task_delivery d "
            "JOIN hangar.agent_instance a ON a.id=d.instance_id "
            "WHERE d.node_id=%s AND d.resolved_at IS NULL AND d.state_id IN (1,2,4) "
            "ORDER BY d.created_at,d.dispatch_id",
        ),
        (
            "outcome",
            "SELECT o.id,a.label FROM hangar.task_outcome o "
            "JOIN hangar.task_delivery d ON d.dispatch_id=o.dispatch_id "
            "JOIN hangar.agent_instance a ON a.id=d.instance_id "
            "WHERE d.node_id=%s AND o.state_id=1 ORDER BY o.created_at,o.id",
        ),
        (
            "thread_loss",
            "SELECT l.id,a.label FROM hangar.thread_loss l "
            "JOIN hangar.thread_binding b ON b.id=l.thread_binding_id "
            "JOIN hangar.agent_instance a ON a.id=b.instance_id "
            "WHERE a.node_id=%s AND l.reported_at IS NULL ORDER BY l.created_at,l.id",
        ),
    ]:
        rows = await (await connection.execute(query, (node_id,))).fetchall()
        result.extend({"kind": kind, "id": str(row["id"]), "label": row["label"]} for row in rows)
    return result
