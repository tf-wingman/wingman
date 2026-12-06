"""Freeze mutable delivery evidence alongside immutable transcript entry identities."""


async def read(connection, conversation_id):
    return await (
        await connection.execute(
            "SELECT e.id,e.sequence,l.task_entry_id,CASE e.actor_kind_id "
            "WHEN 1 THEN 'Commander' WHEN 3 THEN 'Hangar' ELSE a.label END AS actor_label,"
            "CASE WHEN d.id IS NOT NULL THEN ds.code "
            "WHEN o.state_id=2 THEN 'delivered' WHEN o.state_id=3 THEN 'rejected' "
            "WHEN o.state_id=1 AND o.attempted_at IS NOT NULL AND o.error_code IN "
            "('formation_reply_unconfirmed','formation_unavailable') THEN 'uncertain' "
            "WHEN o.state_id=1 THEN 'accepted' END AS delivery_state,"
            "CASE WHEN m.id IS NOT NULL THEN jsonb_build_object("
            "'platform',p.code,'direction',"
            "CASE WHEN e.kind_id=1 THEN 'inbound' ELSE 'outbound' END,"
            "'account_id',c.id,'external_account_id',c.external_account_id,'dm_id',m.dm_id,"
            "'source_message_id',m.id,'platform_message_id',m.platform_message_id,"
            "'delivery_outcome',NULL) END AS dm "
            "FROM hangar.conversation_entry e "
            "LEFT JOIN hangar.agent_instance a ON a.id=e.actor_agent_id "
            "LEFT JOIN hangar.conversation_entry_in_task_entry l ON l.conversation_entry_id=e.id "
            "LEFT JOIN hangar.task_delivery d ON d.input_entry_id=e.id "
            "LEFT JOIN hangar.task_delivery_state ds ON ds.id=d.state_id "
            "LEFT JOIN hangar.task_outcome o ON o.conversation_entry_id=e.id "
            "LEFT JOIN hangar.inbound_message m ON m.id=e.source_message_id "
            "LEFT JOIN hangar.chat_account c ON c.id=m.account_id "
            "LEFT JOIN hangar.chat_platform p ON p.id=c.platform_id "
            "WHERE e.conversation_id=%s ORDER BY e.sequence",
            (conversation_id,),
        )
    ).fetchall()
