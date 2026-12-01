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
    telegram = Obj(spec=InterfaceConfig(name='tg', platform='telegram', agent='Lead', token_key='TOKEN', allowlist_key='USERS'),
                   ready=True, send=AsyncMock())
    discord = Obj(spec=InterfaceConfig(name='dc', platform='discord', agent='Lead', token_key='TOKEN', allowlist_key='USERS'),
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
    spec = InterfaceConfig(name='test', platform='discord', agent='Lead', token_key='TOKEN', allowlist_key='USERS')
    client = Discord(spec, 'test-token', {'allowed'}, {'1'}, hub)
    try:
        assert client.allowed_guilds == {'1'}
        assert client.intents.dm_messages and client.intents.guild_messages
        assert not client.intents.voice_states and not client.intents.message_content
    finally:
        await client.close()


def test_unmentioned_routing_requires_sole_wingman_and_honors_explicit_mentions():
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=Obj(id=1),
                  mentions=[], content='Hello', channel=Obj(id=42), id=3)
    def route(sole=True):
        return discord_input(message, 99, {'allowed'}, {'1'},
                             sole_wingman=sole, wingman_bot_ids={99, 100})
    assert route()['text'] == 'Hello'
    assert route(False) is None
    message.mentions = [Obj(id=777, bot=True)]  # unrelated bot must not suppress routing
    assert route()['text'] == 'Hello'
    message.mentions = [Obj(id=100)]
    assert route() is None
    message.mentions = [Obj(id=99)]
    assert route(False)['text'] == 'Hello'
    message.mentions = [Obj(id=99), Obj(id=100)]
    assert route(False)['text'] == 'Hello'  # intentional mentions of both still work
    message.guild.id = 2
    assert route() is None
    message.guild.id = 1
    message.author.name = 'Stranger'
    assert route() is None
    message.author.name = 'Allowed'; message.author.bot = True
    assert route() is None
    message.author.bot = False; message.content = '   '
    assert route() is None


@pytest.mark.asyncio
@pytest.mark.parametrize('visible,expected', [(True, False), (False, True)])
async def test_room_lookup_inspects_only_registered_bots_even_when_offline(visible, expected):
    from wingman.interfaces import Discord
    spec = InterfaceConfig(name='test', platform='discord', agent='Lead', token_key='TOKEN', allowlist_key='USERS')
    client = Discord(spec, 'test-token', {'allowed'}, {'1'}, Obj(), ['99', '100'])
    client._connection.user = Obj(id=99)
    guild = Obj(fetch_member=AsyncMock(return_value=Obj(id=100, status='offline')))
    channel = Obj(permissions_for=lambda m: Obj(view_channel=visible))
    try:
        assert client.intents.message_content
        assert not client.intents.members and not client.intents.voice_states
        assert await client.sole_wingman_in_room(Obj(guild=guild, channel=channel)) is expected
        guild.fetch_member.assert_awaited_once_with(100)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_room_lookup_absence_failure_timeout_cancellation_and_private_threads():
    import asyncio
    import discord
    from unittest.mock import Mock
    from wingman.interfaces import Discord
    spec = InterfaceConfig(name='test', platform='discord', agent='Lead', token_key='TOKEN', allowlist_key='USERS')
    client = Discord(spec, 'test-token', {'allowed'}, {'1'}, Obj(), ['99', '100'])
    client._connection.user = Obj(id=99)
    missing = discord.NotFound(Obj(status=404, reason='Not Found'), 'Missing')
    failed = discord.Forbidden(Obj(status=403, reason='Forbidden'), 'Forbidden')
    guild = Obj(fetch_member=AsyncMock(side_effect=missing))
    channel = Mock(spec=discord.Thread)
    channel.is_private.return_value = True
    channel.permissions_for.return_value = Obj(view_channel=True, manage_threads=False)
    message = Obj(guild=guild, channel=channel)
    try:
        assert await client.sole_wingman_in_room(message)
        for failure in [failed, TimeoutError()]:
            guild.fetch_member.side_effect = failure
            assert not await client.sole_wingman_in_room(message)
        guild.fetch_member.side_effect = asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError):
            await client.sole_wingman_in_room(message)
        guild.fetch_member.side_effect = None
        guild.fetch_member.return_value = Obj(id=100)
        channel.fetch_member = AsyncMock(side_effect=missing)
        assert await client.sole_wingman_in_room(message)
        channel.fetch_member.side_effect = None
        assert not await client.sole_wingman_in_room(message)
        channel.fetch_member.side_effect = failed
        assert not await client.sole_wingman_in_room(message)
        channel.permissions_for.return_value.manage_threads = True
        assert not await client.sole_wingman_in_room(message)
        channel.is_private.return_value = False
        channel.permissions_for.return_value.manage_threads = False
        assert not await client.sole_wingman_in_room(message)
        client.wingman_bot_ids = {100}  # incomplete/misconfigured registry fails closed
        guild.fetch_member.reset_mock()
        assert not await client.sole_wingman_in_room(message)
        guild.fetch_member.assert_not_awaited()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_five_adapters_route_only_to_single_visible_wingman():
    from unittest.mock import Mock
    from wingman.interfaces import Discord
    ids = {99, 100, 101, 102, 103}
    clients = []
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=Obj(id=1,
        fetch_member=AsyncMock(side_effect=lambda i: Obj(id=i))),
        mentions=[], content='Hello', channel=Obj(id=42), id=3)
    try:
        for identifier in sorted(ids):
            spec = InterfaceConfig(name='bot'+str(identifier), platform='discord',
                agent='Wingman' if identifier == 99 else 'Lead', token_key='TOKEN', allowlist_key='USERS')
            client = Discord(spec, 'test-token', {'allowed'}, {'1'}, Obj(enqueue=Mock()), ids)
            client._connection.user = Obj(id=identifier)
            clients.append(client)
        # Only bot 99 can view this room; unrelated bot 777 also has access.
        message.channel.permissions_for = lambda member: Obj(view_channel=member.id in {99, 777})
        await clients[0].on_message(message)  # only the visible bot receives the event
        clients[0].hub.enqueue.assert_called_once()
        # In a shared room every bot receives the event, but none may claim it.
        for client in clients: client.hub.enqueue.reset_mock()
        message.channel.permissions_for = lambda member: Obj(view_channel=True)
        for client in clients: await client.on_message(message)
        assert all(not c.hub.enqueue.called for c in clients)
        # Mentioning just one agent must never trigger a membership lookup or another agent.
        message.mentions = [Obj(id=101)]
        message.guild.fetch_member.reset_mock()
        for client in clients: await client.on_message(message)
        assert [c.user.id for c in clients if c.hub.enqueue.called] == [101]
        message.guild.fetch_member.assert_not_awaited()
        # Block strangers, bots, other guilds and empty content before any REST calls.
        for changes in [dict(author=Obj(bot=False, name='Stranger')), dict(author=Obj(bot=True, name='Allowed')),
                        dict(guild=Obj(id=2)), dict(content='   ', mentions=[])]:
            await clients[0].on_message(Obj(**{**vars(message), **changes}))
        message.guild.fetch_member.assert_not_awaited()
        # DMs continue to use the same adapter path without inspecting guild members.
        clients[0].hub.enqueue.reset_mock()
        await clients[0].on_message(Obj(**{**vars(message), 'guild': None, 'mentions': []}))
        clients[0].hub.enqueue.assert_called_once()
        # Reconnect/resume must restore readiness, or queued replies would remain paused.
        await clients[0].on_ready(); await clients[0].on_disconnect()
        assert not clients[0].ready
        await clients[0].on_resumed()
        assert clients[0].ready and clients[0].error is None
    finally:
        for client in clients: await client.close()


@pytest.mark.parametrize('content,parsed,broadcast', [
    ('@here Report your model', True, True),
    ('Hello @here! Report your specs', True, True),
    ('@here', True, True),
    ('@here Report your model', False, False),
    ('@everyone Report your model', True, False),
    ('`@here`', True, False),
    ('@everyone ```\n@here\n```', True, False),
    ('@everyone ``code ` @here``', True, False),
    (r'@everyone \@here', True, False),
    ('@hereafter', True, False),
    ('email@here', True, False),
    ('@here Keep `@here` in the example', True, True),
])
def test_here_requires_real_token_and_gateway_mass_mention_flag(content, parsed, broadcast):
    from wingman.interfaces import discord_here
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=Obj(id=1),
        mentions=[], mention_everyone=parsed, content=content, channel=Obj(id=42), id=3)
    assert discord_here(message) is broadcast
    result = discord_input(message, 99, {'allowed'}, {'1'}, wingman_bot_ids={99, 100})
    if broadcast and content != '@here':
        assert result is not None
    else:
        assert result is None
    if content == '@here Keep `@here` in the example':
        assert result['text'] == 'Keep `@here` in the example'
    # Legacy deployments and bots outside the configured registry do not broadcast.
    assert discord_input(message, 99, {'allowed'}, {'1'}) is None
    assert discord_input(message, 99, {'allowed'}, {'1'}, wingman_bot_ids={100}) is None


@pytest.mark.asyncio
async def test_here_broadcasts_once_to_five_bots_and_keeps_allowlists_and_delivery(tmp_path):
    from wingman.interfaces import Discord
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = Obj(chat=AsyncMock(return_value={'reply': {'text': 'Wingman facts'}}))
    direct = Obj(chat=AsyncMock(return_value={'reply': {'text': 'Lead facts'}}))
    hub = SurfaceHub(config, journal, runtime, direct)
    ids = {99, 100, 101, 102, 103}
    clients = []
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=Obj(id=1), mentions=[Obj(id=99)],
        mention_everyone=True, content='@here Report your model, effort and machine specs', channel=Obj(id=42), id=3)
    try:
        for identifier in sorted(ids):
            spec = InterfaceConfig(name='bot'+str(identifier), platform='discord',
                agent='Wingman' if identifier == 99 else 'Lead', token_key='TOKEN', allowlist_key='USERS')
            client = Discord(spec, 'test-token', {'allowed'}, {'1'}, hub, ids)
            client._connection.user = Obj(id=identifier)
            client.sole_wingman_in_room = AsyncMock(side_effect=AssertionError('Broadcast must skip room lookups'))
            client.send = AsyncMock()
            client.ready = True
            clients.append(client); hub.adapters[spec.name] = client
            await client.on_message(message); await client.on_message(message)
        records = [json.loads(row[0]) for row in journal.db.execute('select value from interface_inbox')]
        assert len(records) == 5  # repeats deduplicate per bot, not across all bots
        for record in records:
            assert record['text'] == 'Report your model, effort and machine specs'
            await hub.process(record)
            assert record['state'] == 'sent'
        assert runtime.chat.await_count == 1 and direct.chat.await_count == 4
        for client in clients:
            client.send.assert_awaited_once()
            value, reply = client.send.call_args.args
            assert value['channel'] == '42' and value['message'] == '3'
            client.sole_wingman_in_room.assert_not_awaited()
        # A real @here cannot bypass either whitelist or the bot-author filter.
        for changes in [dict(author=Obj(bot=False, name='Stranger')), dict(author=Obj(bot=True, name='Allowed')),
                        dict(guild=Obj(id=2))]:
            blocked = Obj(**{**vars(message), **changes, 'id': 4})
            for client in clients: await client.on_message(blocked)
        assert journal.db.execute('select count(*) from interface_inbox').fetchone()[0] == 5
    finally:
        for client in clients: await client.close()
        journal.close()


def test_here_does_not_change_dm_content_or_require_a_registry():
    message = Obj(author=Obj(bot=False, name='Allowed'), guild=None, mentions=[],
                  mention_everyone=True, content='@here Hello', channel=Obj(id=42), id=3)
    assert discord_input(message, 99, {'allowed'}, set())['text'] == '@here Hello'


@pytest.mark.asyncio
async def test_surface_commands_select_granted_profiles_and_isolate_named_agents(tmp_path):
    from wingman.persistence.journal import chat_id
    config = config_for(tmp_path)
    journal = Journal(config.database)
    runtime = Obj(chat=AsyncMock(return_value={'reply': {'text': 'Done'}}))
    direct = Obj(chat=AsyncMock(return_value={'reply': {'text': 'Done'}}))
    hub = SurfaceHub(config, journal, runtime, direct)
    adapter = Obj(spec=InterfaceConfig(name='tg', platform='telegram', agent='Wingman',
                  token_key='TOKEN', allowlist_key='USERS'), ready=True, send=AsyncMock())
    hub.adapters = {'tg': adapter}
    try:
        hub.enqueue(adapter.spec, {'text': '/new codex-management Investigate', 'channel': '42', 'message': '1'})
        record = json.loads(journal.db.execute('select value from interface_inbox').fetchone()[0])
        await hub.process(record)
        event = runtime.chat.call_args.args[0]
        context = journal.get('surface-context:Wingman')
        assert event['runtime'] == 'codex-management' and event['text'] == 'Investigate'
        assert event['conversation_id'] == chat_id('Wingman', context['id'])
        assert event['conversation_id'] != chat_id('ProductManager', context['id'])
        # Retrying a queued input retains its frozen conversation route and defaults.
        record['state'] = 'queued'
        await hub.process(record)
        assert journal.get('surface-context:Wingman') == context
        assert runtime.chat.call_args.args[0] == event
    finally:
        journal.close()
