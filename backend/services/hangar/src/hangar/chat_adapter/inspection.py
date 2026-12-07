"""Project original messages and transfer evidence without admitting or changing them."""

from psycopg import sql

from hangar.chat_adapter.models import AccountView, InboundView, OutboundView


def conditions(cluster_id, filters, *, message_id=None):
    clauses, values = [sql.SQL("a.cluster_id=%s")], [cluster_id]
    for key, column in (
        ("node_id", "a.node_id"),
        ("instance_id", "a.id"),
        ("account_id", "b.id"),
        ("platform", "p.code"),
        ("state", "s.code"),
    ):
        if filters.get(key) is not None:
            clauses.append(sql.SQL(column + "=%s"))
            values.append(filters[key])
    if message_id is not None:
        clauses.append(sql.SQL("m.id=%s"))
        values.append(message_id)
    return sql.SQL(" AND ").join(clauses), values


async def inbox(connection, cluster_id, filters, *, message_id=None):
    where, values = conditions(cluster_id, filters, message_id=message_id)
    rows = await (
        await connection.execute(
            sql.SQL(
                "SELECT m.id,a.node_id,a.id AS instance_id,c.id AS conversation_id,"
                "b.id AS account_id,p.code AS platform,b.external_account_id,"
                "m.platform_message_id,m.dm_id,m.is_dm,m.topic_id,m.sender_handle,m.text,m.arrival_sequence,"
                "m.received_at,s.code AS state,d.prepared_entry_id,d.error_code,"
                "d.attempt_count,d.last_attempt_at,d.retry_at,d.updated_at,"
                "(SELECT earlier.id FROM hangar.inbound_message earlier "
                "JOIN hangar.inbound_delivery ed ON ed.message_id=earlier.id "
                "WHERE earlier.instance_id=m.instance_id AND ed.state_id<>3 "
                "AND earlier.arrival_sequence<m.arrival_sequence "
                "AND d.state_id<>3 ORDER BY earlier.arrival_sequence LIMIT 1) "
                "AS blocked_by_message_id,"
                "COALESCE((SELECT jsonb_agg(jsonb_build_object("
                "'position',f.position,'filename',f.filename,'hash',stored.hash) "
                "ORDER BY f.position) FROM hangar.inbound_attachment f "
                "LEFT JOIN hangar.file_in_inbound_attachment stored "
                "ON stored.inbound_attachment_id=f.id WHERE f.message_id=m.id),'[]') "
                "AS attachments FROM hangar.inbound_message m "
                "JOIN hangar.inbound_delivery d ON d.message_id=m.id "
                "JOIN hangar.inbound_delivery_state s ON s.id=d.state_id "
                "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                "JOIN hangar.conversation c ON c.instance_id=a.id "
                "JOIN hangar.chat_account b ON b.id=m.account_id "
                "JOIN hangar.chat_platform p ON p.id=b.platform_id "
                "WHERE {} ORDER BY m.received_at,m.id"
            ).format(where),
            values,
        )
    ).fetchall()
    return [InboundView.model_validate(row).model_dump(mode="json") for row in rows]


async def outbox(connection, cluster_id, filters, *, message_id=None):
    where, values = conditions(cluster_id, filters, message_id=message_id)
    rows = await (
        await connection.execute(
            sql.SQL(
                "SELECT m.id,a.node_id,a.id AS instance_id,c.id AS conversation_id,"
                "m.conversation_entry_id,m.source_message_id,e.text,s.code AS state,"
                "m.account_id,CASE WHEN m.account_id IS NOT NULL THEN p.code END AS platform,"
                "CASE WHEN m.account_id IS NOT NULL THEN b.external_account_id END "
                "AS external_account_id,m.dm_id,m.selected_at,m.delivered_at,m.error_code,"
                "CASE WHEN origin.id IS NOT NULL THEN origin.is_dm WHEN m.account_id IS NOT NULL "
                "THEN true END AS is_dm,origin.topic_id,m.created_at,m.updated_at,"
                "COALESCE((SELECT jsonb_agg(jsonb_build_object("
                "'position',f.position,'filename',f.filename,'hash',f.hash) ORDER BY f.position) "
                "FROM hangar.file_in_conversation_entry f "
                "WHERE f.conversation_entry_id=e.id),'[]') AS attachments,"
                "COALESCE((SELECT jsonb_agg(jsonb_build_object("
                "'id',part.id,'position',part.position,'kind',part.kind,'text',part.text,"
                "'hash',part.hash,'filename',part.filename,'state',ps.code,"
                "'attempt_count',part.attempt_count,'first_attempt_at',part.first_attempt_at,"
                "'last_attempt_at',part.last_attempt_at,'retry_at',part.retry_at,"
                "'external_message_id',part.external_message_id,'error_code',part.error_code,"
                "'delivered_at',part.delivered_at) ORDER BY part.position) "
                "FROM hangar.outgoing_part part JOIN hangar.chat_send_state ps "
                "ON ps.id=part.state_id WHERE part.message_id=m.id),'[]') AS parts "
                "FROM hangar.outgoing_message m "
                "JOIN hangar.chat_send_state s ON s.id=m.state_id "
                "JOIN hangar.agent_instance a ON a.id=m.instance_id "
                "JOIN hangar.conversation c ON c.instance_id=a.id "
                "JOIN hangar.conversation_entry e ON e.id=m.conversation_entry_id "
                "LEFT JOIN hangar.inbound_message origin ON origin.id=m.source_message_id "
                "LEFT JOIN hangar.chat_account b ON b.id=COALESCE(m.account_id,origin.account_id) "
                "LEFT JOIN hangar.chat_platform p ON p.id=b.platform_id "
                "WHERE {} ORDER BY m.created_at,m.id"
            ).format(where),
            values,
        )
    ).fetchall()
    return [OutboundView.model_validate(row).model_dump(mode="json") for row in rows]


async def accounts(connection, cluster_id, filters):
    where, values = conditions(cluster_id, filters)
    rows = await (
        await connection.execute(
            sql.SQL(
                "SELECT b.id,a.node_id,b.instance_id,p.code AS platform,b.external_account_id,"
                "COALESCE(s.state,'never_seen') AS state,s.error_code,s.observed_at "
                "FROM hangar.chat_account b "
                "JOIN hangar.chat_platform p ON p.id=b.platform_id "
                "JOIN hangar.agent_instance a ON a.id=b.instance_id "
                "LEFT JOIN hangar.chat_account_state s ON s.account_id=b.id "
                "WHERE {} ORDER BY b.created_at,b.id"
            ).format(where),
            values,
        )
    ).fetchall()
    return [AccountView.model_validate(row).model_dump(mode="json") for row in rows]
