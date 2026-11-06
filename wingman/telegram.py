"""Telegram private-chat ingress and a durable outbound queue."""
import asyncio
import json
import time
import httpx
from .store import dumps, uid

BUTLER_SILENCE_SECONDS = 600


class TelegramAPIError(RuntimeError):
    def __init__(self, method, code, description, retry_after=None):
        self.code, self.retry_after = code, retry_after
        super().__init__(f'Telegram {method}: API error {code}: {description}')


class Telegram:
    def __init__(self, config, store):
        self.config, self.s = config, store
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(40, connect=10))
        self.online = False
        self.error = None

    async def api(self, method, data=None):
        try:
            response = await self.http.post(f'https://api.telegram.org/bot{self.config.token}/{method}', json=data or {})
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # httpx exception strings contain the credential-bearing URL; never persist them.
            raise RuntimeError(f'Telegram {method}: {type(exc).__name__}; outcome may be unknown') from None
        if not payload.get('ok'):
            raise TelegramAPIError(method, payload.get('error_code'), payload.get('description', 'unknown'),
                                   payload.get('parameters', {}).get('retry_after'))
        return payload['result']

    async def check(self):
        if not self.config.token:
            raise RuntimeError('Missing TELEGRAM_BOT_TOKEN in .secret')
        if not self.config.username:
            raise RuntimeError('Missing TELEGRAM_ALLOWED_USERNAME in .secret')
        bot = await self.api('getMe')
        hook = await self.api('getWebhookInfo')
        if hook.get('url'):
            raise RuntimeError('Bot has an existing webhook; long polling not started')
        self.online = True
        self.error = None
        self.s.set_meta('bot_username', bot['username'])
        return {'id': bot['id'], 'username': bot['username'], 'webhook': False}

    def reconcile_operator(self):
        """Retire the previous account's binding and unsent messages before polling."""
        s = self.s
        with s.tx():
            previous = s.meta('telegram_bound_username')
            if previous is None and s.meta('telegram_user_id') is not None:
                row = s.one('select payload from telegram_updates where accepted=1 order by id desc limit 1')
                previous = json.loads(row['payload']).get('message', {}).get('from', {}).get('username') if row else None
            if previous and previous.casefold() == self.config.username.casefold():
                s.set_meta('telegram_bound_username', self.config.username)
                return
            if s.meta('chat_id') is not None or s.meta('telegram_user_id') is not None:
                s.execute("delete from meta where key in ('telegram_user_id','chat_id','telegram_bound_username','telegram_latest_inbound')")
                s.execute("update outbox set state='cancelled',error='Telegram operator changed' where state='pending'")
                s.execute("""update jobs set state='cancelled',error='Telegram operator changed',finished=?
                             where state='queued' and (kind in ('telegram','corporate','corporate_result','corporate_nudge')
                                 or kind like 'maintenance_%' or agent_id='Butler')""",
                          (time.time(),))
                s.execute("""update maintenance_tasks set state='blocked',error='Telegram operator changed',updated=?
                             where state in ('building','review','approved')""", (time.time(),))
                s.execute("update job_interrupts set state='obsolete',error='Telegram operator changed' where state='pending'")
                s.event('telegram.operator_reset', {})

    def ingest(self, update):
        s = self.s
        with s.tx():
            if s.one('select id from telegram_updates where id=?', (update['update_id'],)):
                return False
            msg = update.get('message', {})
            sender, chat = msg.get('from', {}), msg.get('chat', {})
            bound = s.meta('telegram_user_id')
            allowed = (self.config.username and chat.get('type') == 'private' and not sender.get('is_bot') and
                       sender.get('username', '').lower() == self.config.username.lower() and
                       (bound is None or bound == sender.get('id')))
            text = msg.get('text', '')
            accepted = bool(allowed and text)
            # Do not retain the content of messages from unauthorized accounts.
            s.execute('insert into telegram_updates values(?,?,?,?)',
                      (update['update_id'], dumps(update if accepted else {'update_id': update['update_id'], 'ignored': True}),
                       int(accepted), time.time()))
            s.set_meta('telegram_offset', update['update_id'] + 1)
            if not accepted:
                return False
            if s.meta('chat_id') != chat['id']:
                s.execute('update projects set chat_id=?', (chat['id'],))
            s.set_meta('telegram_user_id', sender['id'])
            s.set_meta('telegram_bound_username', self.config.username)
            s.set_meta('chat_id', chat['id'])
            now = time.time()
            stamp = msg.get('date')
            s.set_meta('telegram_latest_inbound', {'id': update['update_id'], 'chat_id': chat['id'],
                       'at': min(now, stamp) if isinstance(stamp, (int, float)) and stamp > 0 else now,
                       'text': text[:500]})
            reply = msg.get('reply_to_message', {})
            original = s.one('select question_id,text from outbox where chat_id=? and message_id=?',
                             (chat['id'], reply.get('message_id', -1)))
            body = {'source': 'authorized_human_telegram', 'chat_id': chat['id'],
                    'message_id': msg['message_id'], 'text': text,
                    'reply_to': original or {'text': reply.get('text', '')},
                    'open_questions': s.rows("select * from questions where status='open' order by created")}
            s.enqueue('Butler', dumps(body), kind='telegram', dedupe=f'telegram:{update["update_id"]}')
            s.event('telegram.received', {'message_id': msg['message_id'], 'chat_id': chat['id']}, 'Butler')
        return True

    def fallback_due(self, inbound, now):
        return bool(inbound and inbound['chat_id'] == self.s.meta('chat_id')
                    and now - inbound['at'] >= BUTLER_SILENCE_SECONDS
                    and not self.s.one("select id from outbox where chat_id=? and state='sent' and sent_at>=?",
                                       (inbound['chat_id'], inbound['at'])))

    def enqueue_silence_update(self, now=None):
        if not self.online:
            return False
        s, now = self.s, time.time() if now is None else now
        with s.tx():
            inbound = s.meta('telegram_latest_inbound')
            if not self.fallback_due(inbound, now):
                return False
            if s.one('select id from outbox where fallback_for=?', (inbound['id'],)):
                return False
            jobs = {r['state']: r['n'] for r in s.rows(
                "select state,count(*) n from jobs where state in ('queued','running') group by state")}
            pending = s.one("select count(*) n from questions where status='open'")['n']
            active = s.rows("select name,status from projects where status!='completed' order by updated desc limit 2")
            projects = '; '.join(f"{p['name'][:45]} ({p['status'].replace('_',' ')})" for p in active)
            request = ' '.join(inbound['text'].split())[:90]
            text = (f'Quick update: no reply yet on “{request}”. '
                    f'{jobs.get("running", 0)} active, {jobs.get("queued", 0)} queued, {pending} open questions.'
                    + (f' {projects}.' if projects else ''))
            s.execute('insert into outbox(id,chat_id,text,created,fallback_for) values(?,?,?,?,?)',
                      (uid('out'), inbound['chat_id'], text, now, inbound['id']))
            s.event('telegram.silence_update', {'update_id': inbound['id']}, 'Butler')
            return True

    async def poll(self):
        failures = 0
        while True:
            try:
                if not self.online:
                    await self.check()
                updates = await self.api('getUpdates', {'offset': self.s.meta('telegram_offset', 0),
                                          'timeout': 25, 'allowed_updates': ['message']})
                for update in updates:
                    self.ingest(update)
                self.s.set_meta('telegram_last_poll', time.time())
                self.error, failures = None, 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.error = str(exc)
                failures += 1
                if failures == 1 or failures % 10 == 0:
                    self.s.event('telegram.poll_error', {'error': self.error})
                await asyncio.sleep(min(30, 2 ** min(failures, 5)))

    async def send_one(self):
        s = self.s
        if s.meta('telegram_send_after', 0) > time.time():
            return False
        with s.tx():
            out = s.one("select * from outbox where state='pending' order by fallback_for is not null,created limit 1")
            if not out:
                return False
            inbound = s.meta('telegram_latest_inbound')
            if out['chat_id'] != s.meta('chat_id') or (out['fallback_for'] is not None and (
                    not inbound or inbound['id'] != out['fallback_for'] or not self.fallback_due(inbound, time.time()))):
                s.execute("update outbox set state='cancelled',error='Superseded Telegram delivery' where id=?", (out['id'],))
                return True
            s.execute("update outbox set state='sending' where id=?", (out['id'],))
        try:
            sent = await self.api('sendMessage', {'chat_id': out['chat_id'], 'text': out['text'],
                                                 'link_preview_options': {'is_disabled': True}})
        except TelegramAPIError as exc:
            with s.tx():
                if exc.code == 429:
                    # Explicit rejection is known not to have sent; Telegram supplies a safe retry time.
                    s.execute("update outbox set state='pending',error=? where id=?", (str(exc), out['id']))
                    s.set_meta('telegram_send_after', time.time() + max(1, exc.retry_after or 5))
                    s.event('telegram.rate_limited', {'outbox_id': out['id'], 'retry_after': exc.retry_after})
                else:
                    s.execute("update outbox set state='failed',error=? where id=?", (str(exc), out['id']))
                    s.event('telegram.send_rejected', {'outbox_id': out['id'], 'error': str(exc)}, 'Butler')
                    s.enqueue('ProjectMaster', f'Telegram rejected outbound message {out["id"]}: {exc}. '
                              'Inspect the failure and coordinate recovery; it was not sent.',
                              kind='delivery_error', dedupe='delivery-error:' + out['id'])
            return True
        except Exception as exc:
            # Even a timeout can mean sent. Keep visible, never duplicate automatically.
            with s.tx():
                s.execute("update outbox set state='uncertain',error=? where id=?", (str(exc), out['id']))
                s.event('telegram.send_uncertain', {'outbox_id': out['id'], 'error': str(exc)}, 'Butler')
                s.enqueue('ProjectMaster', f'Telegram message {out["id"]} has uncertain delivery. '
                          'Inspect tracker. Do not blindly resend; ask Butler to reconcile with human next time they contact us.',
                          kind='delivery_error', dedupe='delivery-error:' + out['id'])
            return True
        with s.tx():
            s.execute("update outbox set state='sent',message_id=?,error=null,sent_at=? where id=?",
                      (sent['message_id'], time.time(), out['id']))
            s.set_meta('telegram_send_after', time.time() + 1.05)
            s.event('telegram.sent', {'outbox_id': out['id'], 'message_id': sent['message_id']}, 'Butler')
        return True

    async def send_loop(self):
        while True:
            self.enqueue_silence_update()
            if not await self.send_one():
                await asyncio.sleep(.5)
            else:
                await asyncio.sleep(.1)

    async def close(self):
        await self.http.aclose()
