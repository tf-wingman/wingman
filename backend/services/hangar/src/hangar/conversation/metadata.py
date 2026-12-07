"""Freeze mutable delivery evidence alongside immutable transcript entry identities."""


async def read(connection, conversation_id):
    return await (
        await connection.execute(
            "SELECT e.id,e.sequence,l.task_entry_id,CASE e.actor_kind_id "
            "WHEN 1 THEN 'Commander' WHEN 3 THEN 'Hangar' ELSE a.label END AS actor_label,"
            "CASE WHEN d.id IS NOT NULL THEN ds.code "
            "WHEN g.state_id=1 THEN 'accepted' WHEN g.state_id=2 THEN 'started' "
            "WHEN g.state_id=3 THEN 'delivered' WHEN g.state_id=4 THEN 'uncertain' "
            "WHEN g.state_id=5 THEN 'rejected' "
            "WHEN o.state_id=2 THEN 'delivered' WHEN o.state_id=3 THEN 'rejected' "
            "WHEN o.state_id=1 AND o.attempted_at IS NOT NULL AND o.error_code IN "
            "('formation_reply_unconfirmed','formation_unavailable') THEN 'uncertain' "
            "WHEN o.state_id=1 THEN 'accepted' END AS delivery_state,"
            "CASE WHEN m.id IS NOT NULL OR g.account_id IS NOT NULL THEN jsonb_build_object("
            "'platform',p.code,'direction',"
            "CASE WHEN e.kind_id=1 THEN 'inbound' ELSE 'outbound' END,"
            "'account_id',c.id,'external_account_id',c.external_account_id,"
            "'dm_id',COALESCE(g.dm_id,m.dm_id),'is_dm',COALESCE(m.is_dm,true),'topic_id',m.topic_id,"
            "'source_message_id',m.id,'platform_message_id',m.platform_message_id,"
            "'delivery_outcome',CASE WHEN g.id IS NOT NULL THEN jsonb_build_object("
            "'state',gs.code,'error_code',g.error_code,'selected_at',g.selected_at,"
            "'delivered_at',g.delivered_at,'external_message_ids',COALESCE((SELECT "
            "jsonb_agg(p.external_message_id ORDER BY p.position) FROM hangar.outgoing_part p "
            "WHERE p.message_id=g.id AND p.state_id=3),'[]'::jsonb)) END) END AS dm "
            "FROM hangar.conversation_entry e "
            "LEFT JOIN hangar.agent_instance a ON a.id=e.actor_agent_id "
            "LEFT JOIN hangar.conversation_entry_in_task_entry l ON l.conversation_entry_id=e.id "
            "LEFT JOIN hangar.task_delivery d ON d.input_entry_id=e.id "
            "LEFT JOIN hangar.task_delivery_state ds ON ds.id=d.state_id "
            "LEFT JOIN hangar.task_outcome o ON o.conversation_entry_id=e.id "
            "LEFT JOIN hangar.outgoing_message g ON g.conversation_entry_id=e.id "
            "LEFT JOIN hangar.chat_send_state gs ON gs.id=g.state_id "
            "LEFT JOIN hangar.inbound_message m ON m.id=e.source_message_id "
            "LEFT JOIN hangar.chat_account c ON c.id=COALESCE(g.account_id,m.account_id) "
            "LEFT JOIN hangar.chat_platform p ON p.id=c.platform_id "
            "WHERE e.conversation_id=%s ORDER BY e.sequence",
            (conversation_id,),
        )
    ).fetchall()
