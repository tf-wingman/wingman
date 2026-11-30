"""Text-only adapters. Wingman SQLite owns context, ingress and delivery state."""
import asyncio
import hashlib
import json
import re
import time
import uuid

import discord
import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

from wingman.private_config import read_secrets


class InterfaceConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(pattern=r'^[A-Za-z0-9_-]{1,60}$')
    platform: Literal['telegram', 'discord']
    agent: Literal['Wingman', 'Lead']
    token_key: str = Field(min_length=1)
    allowlist_key: str = Field(min_length=1)
    guilds_key: str | None = None

    @field_validator('agent', mode='before')
    @classmethod
    def legacy_agent(cls, value):
        return {'Butler': 'Wingman', 'Ego': 'Lead'}.get(value, value)


def names(value):
    return {v.strip().removeprefix('@').casefold() for v in value.split(',') if v.strip()}


def telegram_input(update, allowed):
    msg = update.get('message', {})
    author = msg.get('from', {})
    if (author.get('is_bot') or author.get('username', '').casefold() not in allowed
            or msg.get('chat', {}).get('type') != 'private' or not msg.get('text', '').strip()):
        return None
    return {'text': msg['text'], 'channel': str(msg['chat']['id']), 'message': str(msg['message_id'])}


# Skip code spans/fences and escaped tokens; the gateway flag must also confirm
# a real mass mention. Discord uses the same flag for @here and @everyone.
DISCORD_HERE = re.compile(r'(`+).*?\1|(?<![\w\\])@here(?!\w)', re.DOTALL)


def discord_here(message):
    return bool(getattr(message, 'mention_everyone', False) and any(
        match[1] is None for match in DISCORD_HERE.finditer(message.content)))


def discord_input(message, bot_id, allowed, guilds, *, sole_wingman=False, wingman_bot_ids=()):
    if message.author.bot or message.author.name.casefold() not in allowed:
        return None
    broadcast = False
    if message.guild:
        mentions = {u.id for u in message.mentions}
        if str(message.guild.id) not in guilds:
            return None
        broadcast = bot_id in wingman_bot_ids and discord_here(message)
        if (bot_id not in mentions and not broadcast
                and not (sole_wingman and not mentions.intersection(wingman_bot_ids))):
            return None
    text = re.sub(r'<@!?' + str(bot_id) + r'>', '', message.content).strip()
    if broadcast:
        text = DISCORD_HERE.sub(lambda match: match[0] if match[1] else '', text).strip()
    if not text:
        return None
    return {'text': text, 'channel': str(message.channel.id), 'message': str(message.id)}


def chunks(text, limit):
    # Both APIs bound strings in UTF-16 code units. Avoid splitting surrogate pairs.
    result, part, size = [], [], 0
    for char in text:
        units = 2 if ord(char) > 0xffff else 1
        if size + units > limit:
            result.append(''.join(part)); part, size = [], 0
        part.append(char); size += units
    if part:
        result.append(''.join(part))
    return result or ['(No text response)']


class Telegram:
    def __init__(self, spec, token, allowed, hub):
        self.spec, self.token, self.allowed, self.hub = spec, token, allowed, hub
        self.http = httpx.AsyncClient(timeout=40, trust_env=False)
        self.ready, self.error = False, None

    async def api(self, method, data):
        response = await self.http.post('https://api.telegram.org/bot' + self.token + '/' + method, json=data)
        if response.status_code != 200 or not response.json().get('ok'):
            # Never include a token-bearing URL or provider response in diagnostics.
            raise RuntimeError('Telegram API request failed (HTTP ' + str(response.status_code) + ')')
        return response.json()['result']

    async def run(self):
        offset_key = 'telegram-offset:' + self.spec.name
        while True:
            try:
                updates = await self.api('getUpdates', {'offset': self.hub.journal.get(offset_key, 0),
                    'timeout': 25, 'allowed_updates': ['message']})
                self.ready, self.error = True, None
                for update in updates:
                    value = telegram_input(update, self.allowed)
                    if value:
                        self.hub.enqueue(self.spec, value)
                    # Persist input before acknowledging it to Telegram.
                    self.hub.journal.set(offset_key, update['update_id'] + 1)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.ready, self.error = False, 'Telegram connection unavailable'
                await asyncio.sleep(5)

    async def send(self, value, text):
        await self.api('sendMessage', {'chat_id': value['channel'], 'text': text,
            'reply_parameters': {'message_id': int(value['message']), 'allow_sending_without_reply': True}})

    async def close(self):
        await self.http.aclose()


class Discord(discord.Client):
    def __init__(self, spec, token, allowed, guilds, hub, wingman_bot_ids=()):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.dm_messages = True
        # Opt in only for deployments that configure the complete bot registry.
        intents.message_content = bool(wingman_bot_ids)
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none(),
                         max_messages=None, enable_debug_events=False)
        self.spec, self.token, self.allowed, self.allowed_guilds, self.hub = spec, token, allowed, guilds, hub
        self.ready, self.error = False, None
        self.wingman_bot_ids = {int(value) for value in wingman_bot_ids}

    async def sole_wingman_in_room(self, message):
        if self.user.id not in self.wingman_bot_ids:
            return False
        try:
            async with asyncio.timeout(10):
                for identifier in self.wingman_bot_ids - {self.user.id}:
                    # An incomplete gateway member cache cannot prove absence.
                    # Inspect only registered Wingman IDs, never arbitrary bots.
                    try:
                        member = await message.guild.fetch_member(identifier)
                    except discord.NotFound:
                        continue
                    permissions = message.channel.permissions_for(member)
                    if not permissions.view_channel:
                        continue
                    if (isinstance(message.channel, discord.Thread) and message.channel.is_private()
                            and not permissions.manage_threads):
                        try:
                            await message.channel.fetch_member(identifier)
                        except discord.NotFound:
                            continue
                    # Offline bots still count if they can access the room.
                    return False
                return True
        except (discord.HTTPException, TimeoutError):
            # Require an explicit mention when room access cannot be determined.
            return False

    async def on_ready(self):
        self.ready, self.error = True, None

    async def on_disconnect(self):
        self.ready = False

    async def on_resumed(self):
        self.ready, self.error = True, None

    async def on_error(self, event, *args, **kwargs):
        self.error = 'Discord event failed'

    async def on_message(self, message):
        if message.author.bot or message.author.name.casefold() not in self.allowed:
            return
        sole = False
        if message.guild:
            if str(message.guild.id) not in self.allowed_guilds:
                return
            if (message.content.strip()
                    and not (self.user.id in self.wingman_bot_ids and discord_here(message))
                    and not {u.id for u in message.mentions}.intersection(self.wingman_bot_ids | {self.user.id})):
                sole = await self.sole_wingman_in_room(message)
        value = discord_input(message, self.user.id, self.allowed, self.allowed_guilds,
                              sole_wingman=sole, wingman_bot_ids=self.wingman_bot_ids)
        if value:
            self.hub.enqueue(self.spec, value)

    async def run_adapter(self):
        try:
            await self.start(self.token, reconnect=True)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.error, self.ready = 'Discord connection unavailable', False

    async def send(self, value, text):
        channel = self.get_partial_messageable(int(value['channel']))
        await channel.send(text, reference=discord.MessageReference(
            message_id=int(value['message']), channel_id=int(value['channel']), fail_if_not_exists=False))


class SurfaceHub:
    def __init__(self, config, journal, runtime, direct):
        self.config, self.journal, self.runtime, self.direct = config, journal, runtime, direct
        self.adapters, self.jobs = {}, []
        private = read_secrets(config.secret_file)
        journal.db.execute('create table if not exists interface_inbox (id text primary key, value text not null)')
        for spec in config.interfaces:
            if not private.get(spec.token_key) or not names(private.get(spec.allowlist_key, '')):
                raise ValueError('Every configured interface requires a private token and username allowlist')
            allowed = names(private[spec.allowlist_key])
            if spec.platform == 'telegram':
                adapter = Telegram(spec, private[spec.token_key], allowed, self)
            else:
                guilds = set(private.get(spec.guilds_key, '').split(',')) if spec.guilds_key else set()
                if not guilds or '' in guilds or not all(g.strip().isdigit() for g in guilds):
                    raise ValueError('Discord requires private allowed guild IDs')
                adapter = Discord(spec, private[spec.token_key], allowed, {g.strip() for g in guilds}, self,
                                  config.discord_bot_ids)
            self.adapters[spec.name] = adapter

    def enqueue(self, spec, value):
        identifier = hashlib.sha256((spec.name + ':' + value['channel'] + ':' + value['message']).encode()).hexdigest()
        record = {**value, 'adapter': spec.name, 'agent': spec.agent, 'request_id': identifier,
                  'state': 'queued', 'sent': 0, 'at': time.time()}
        self.journal.db.execute('insert or ignore into interface_inbox values (?,?)', (identifier, json.dumps(record)))

    def save(self, value):
        self.journal.db.execute('update interface_inbox set value=? where id=?', (json.dumps(value), value['request_id']))

    async def process(self, value):
        adapter = self.adapters.get(value['adapter'])
        if not adapter or not adapter.ready:
            return
        if value['state'] == 'queued':
            agent = {'Butler': 'Wingman', 'Ego': 'Lead'}.get(value['agent'], value['agent'])
            backend = None
            text = value['text']
            context_key = 'surface-context:' + {'Wingman': 'Butler', 'Lead': 'Ego'}[agent]
            context = self.journal.get(context_key, {'id': 'interface-human', 'backend': None})
            if text.startswith('/new '):
                command = text.split(maxsplit=2)
                if command[1] in {'codex', 'opencode'}:
                    context = {'id': uuid.uuid4().hex, 'backend': command[1]}
                    self.journal.set(context_key, context)
                    text = command[2] if len(command) > 2 else 'A new conversation is ready. Greet the human briefly.'
            # Freeze the conversation route with the incoming message for crash recovery.
            if 'context' not in value:
                value['context'] = context
                self.save(value)
            context = value['context']
            backend = context['backend']
            # Explicit pre-start runtime choice from either messaging surface.
            if text.startswith('/codex '):
                backend, text = 'codex', text[len('/codex '):]
            elif text.startswith('/opencode '):
                backend, text = 'opencode', text[len('/opencode '):]
            if agent == 'Lead':
                result = await self.direct.chat(text, value['request_id'], context['id'], backend=backend)
            else:
                result = await self.runtime.chat({'id': 'human-' + value['request_id'],
                    'request_id': value['request_id'], 'conversation_id': context['id'],
                    'role': 'user', 'text': text, 'actor': 'human', 'at': value['at'], 'backend': backend})
            value.update(state='sending', reply=result['reply']['text'])
            self.save(value)
        parts = chunks(value['reply'], 1900 if adapter.spec.platform == 'discord' else 4000)
        for index in range(value['sent'], len(parts)):
            await adapter.send(value, parts[index])
            value['sent'] = index + 1
            self.save(value)
        value['state'] = 'sent'
        self.save(value)

    async def deliver(self):
        while True:
            records = [json.loads(row[0]) for row in self.journal.db.execute('select value from interface_inbox')]
            for value in sorted(records, key=lambda v: v['at']):
                if value['state'] == 'sent':
                    continue
                try:
                    await self.process(value)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    adapter = self.adapters.get(value['adapter'])
                    if adapter:
                        adapter.error = 'Pending message could not finish; delivery will retry'
            await asyncio.sleep(1)

    def start(self):
        self.jobs = [asyncio.create_task(a.run() if isinstance(a, Telegram) else a.run_adapter())
                     for a in self.adapters.values()]
        self.jobs.append(asyncio.create_task(self.deliver()))

    def status(self):
        return [{'name': name, 'platform': a.spec.platform, 'agent': a.spec.agent,
                 'connected': a.ready, 'error': a.error} for name, a in self.adapters.items()]

    async def close(self):
        for job in self.jobs:
            job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        await asyncio.gather(*(a.close() for a in self.adapters.values()), return_exceptions=True)
