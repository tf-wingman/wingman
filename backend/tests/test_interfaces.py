from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock
import json
import pytest

from support import config_for
from wingman.interfaces import telegram_input, discord_input, chunks, SurfaceHub, InterfaceConfig
from wingman.persistence.journal import Journal


def test_platform_whitelists_dms_mentions_and_text_only():
    update = {'message': {'from': {'username': 'Allowed', 'is_bot': False},
        'chat': {'id': 42, 'type': 'private'}, 'message_id': 3, 'text': 'Hello'}}
    assert telegram_input(update, {'allowed'})['channel'] == '42'
    assert telegram_input(update, {'another'}) is None
    update['message']['chat']['type'] = 'group'
    assert telegram_input(update, {'allowed'}) is None
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=Obj(id=1), mentions=[], content='<@99> Hello',
                  channel=Obj(id=42), id=3)
    assert discord_input(message, 99, {'allowed'}, {'1'}) is None
    message.mentions = [Obj(id=99)]
    assert discord_input(message, 99, {'allowed'}, {'1'})['text'] == 'Hello'
    assert discord_input(message, 99, {'allowed'}, {'2'}) is None
    message.guild = None; message.content = 'DM'; message.mentions = []
    assert discord_input(message, 99, {'allowed'}, set())['text'] == 'DM'
    assert discord_input(message, 99, {'another'}, set()) is None
    message.author.bot = True
    assert discord_input(message, 99, {'allowed'}, set()) is None
    text = 'abc😀' * 1000
    parts = chunks(text, 1900)
    assert ''.join(parts) == text
    assert all(len(p.encode('utf-16-le')) // 2 <= 1900 for p in parts)


@pytest.mark.asyncio
async def test_db_ingress_dedup_origin_delivery_and_cross_surface_context(tmp_path):
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = Obj(chat=AsyncMock(return_value={'reply': {'text': 'reply'}}))
    direct = Obj(chat=AsyncMock(return_value={'reply': {'text': 'reply😀' * 700}}))
    hub = SurfaceHub(config, journal, runtime, direct)
    telegram = Obj(spec=InterfaceConfig(name='tg', platform='telegram', agent='Ego', token_key='TOKEN', allowlist_key='USERS'),
                   ready=True, send=AsyncMock())
    discord = Obj(spec=InterfaceConfig(name='dc', platform='discord', agent='Ego', token_key='TOKEN', allowlist_key='USERS'),
                  ready=True, send=AsyncMock())
    hub.adapters = {'tg': telegram, 'dc': discord}
    try:
        for adapter in [telegram, discord]:
            value = {'text': 'Request', 'channel': '42' if adapter is telegram else '52', 'message': '3'}
            hub.enqueue(adapter.spec, value); hub.enqueue(adapter.spec, value)
        records = [json.loads(row[0]) for row in journal.db.execute('select value from interface_inbox')]
        assert len(records) == 2
        for record in records:
            await hub.process(record)
        assert direct.chat.await_count == 2
        assert {call.args[2] for call in direct.chat.call_args_list} == {'interface-human'}
        assert not runtime.chat.called
        assert all(call.args[0]['channel'] == '42' for call in telegram.send.call_args_list)
        assert all(call.args[0]['channel'] == '52' for call in discord.send.call_args_list)
        # Durable reply/outbox can finish after restart without running the agent again.
        record = {**records[-1], 'state': 'sending', 'sent': 1}
        await hub.process(record)
        assert direct.chat.await_count == 2
        assert record['state'] == 'sent'
    finally:
        journal.close()


@pytest.mark.asyncio
async def test_real_discord_client_initializes_text_only_and_filters_events():
    from wingman.interfaces import Discord
    hub = Obj(enqueue=lambda *args: None)
    spec = InterfaceConfig(name='test', platform='discord', agent='Ego', token_key='TOKEN', allowlist_key='USERS')
    client = Discord(spec, 'test-token', {'allowed'}, {'1'}, hub)
    try:
        assert client.allowed_guilds == {'1'}
        assert client.intents.dm_messages and client.intents.guild_messages
        assert not client.intents.voice_states and not client.intents.message_content
    finally:
        await client.close()
