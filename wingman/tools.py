"""Identity-bound coordination tools and transactional replay protection."""
import json
import re
import time
from pathlib import PurePosixPath
from .store import WORKERS, MASTER_ROLES, uid, dumps
from .maintenance import MAINTAINERS, PRIVATE_KIND, Maintenance

S = {'type': 'string'}
I = {'type': 'integer'}
A = {'type': 'array', 'items': S}


def tool(name, description, props, required=()):
    return {'type': 'function', 'name': name, 'description': description,
            'inputSchema': {'type': 'object', 'properties': props, 'required': list(required),
                            'additionalProperties': False}}


TOOLS = [
    tool('wm_status', 'Read shared project registry, tickets, questions, agents, room messages and pending work. Start each turn here.',
         {'project_id': S}),
    tool('wm_project_create', 'ProjectMaster only: register a new project, create DIRECTIVES, wake ProductMaster and notify Butler.',
         {'slug': S, 'name': S, 'request': S, 'chat_id': I, 'host_id': S}, ['slug', 'name', 'request', 'chat_id']),
    tool('wm_project_update', 'Update project status/summary. Only ProductMaster may complete, after verified tickets and product acceptance.',
         {'project_id': S, 'status': S, 'summary': S}, ['project_id', 'status', 'summary']),
    tool('wm_document', 'List/read/write canonical shared DIRECTIVES Markdown. Writes require expected_version (0 for new). Files mirror atomically.',
         {'project_id': S, 'action': {'type': 'string', 'enum': ['list', 'read', 'write']}, 'path': S,
          'content': S, 'expected_version': I}, ['project_id', 'action']),
    tool('wm_message', 'Post to Room1 or Room2, optionally durably wake target. Role name resolves within current project; exact IDs also accepted.',
         {'project_id': S, 'room': {'type': 'string', 'enum': ['Room1', 'Room2']}, 'target': S, 'body': S}, ['room', 'body']),
    tool('wm_question', 'ProductMaster/TechMaster: persist human questions and assessment context, send to Butler, then yield. Human reply wakes you.',
         {'project_id': S, 'context': S, 'questions': S}, ['project_id', 'context', 'questions']),
    tool('wm_question_answer', 'Butler only: persist actual human response and wake question owner. Never fabricate human answers.',
         {'question_id': S, 'answer': S}, ['question_id', 'answer']),
    tool('wm_telegram', 'Butler only: queue a message to the authorized human chat. Include question_id when asking a persisted question.',
         {'chat_id': I, 'text': S, 'question_id': S}, ['chat_id', 'text']),
    tool('wm_ticket_create', 'TechMaster only: create a stable keyed ticket with specialist role, acceptance, dependency keys/IDs, and disjoint owned paths.',
         {'project_id': S, 'key': S, 'title': S, 'role': S, 'description': S, 'acceptance': S, 'dependencies': A, 'paths': A},
         ['project_id', 'key', 'title', 'role', 'description', 'acceptance', 'dependencies', 'paths']),
    tool('wm_ticket_dispatch', 'TechMaster only: assign and wake an eligible specialist. Dependencies must be done and active file ownership must not overlap.',
         {'ticket_id': S, 'agent_id': S}, ['ticket_id']),
    tool('wm_ticket_update', 'Update owned ticket in_progress/review/blocked with comment/evidence. TechMaster accepts done or returns todo for revisions.',
         {'ticket_id': S, 'status': S, 'comment': S, 'evidence': S}, ['ticket_id', 'status', 'comment']),
    tool('wm_engine_models', 'Masters: inspect connected OpenCode provider/model IDs and variants on the project host. No model turn or auth data.',
         {'project_id': S}, ['project_id']),
    tool('wm_spawn', 'Masters: create a named specialist with optional engine (default codex). OpenCode requires exact provider/model and effort variant; selection is immutable after use. Claude is opt-in per host, accepts an optional model, and does not support effort selection. It stays idle until messaged or assigned a ticket.',
         {'project_id': S, 'role': S, 'instance': S,
          'engine': {'type': 'string', 'enum': ['codex', 'opencode', 'claude']}, 'model': S, 'effort': S},
         ['project_id', 'role', 'instance']),
]


CORPORATE_READ = tool('wm_corporate_read', 'CorporateFixer only: page through read-only Wingman records. '
                      'Use project_id or room to narrow results; for document contents specify path.',
                      {'collection': {'type': 'string', 'enum': ['projects', 'tickets', 'comments', 'messages',
                        'agents', 'jobs', 'questions', 'documents', 'telegram_inbox', 'telegram_outbox']},
                       'project_id': S, 'room': S, 'path': S, 'offset': I, 'limit': I}, ['collection'])
CORPORATE_INTERVENE = tool('wm_corporate_intervene', 'Apply a specific, operator-authorized intervention '
    'to a team agent or job on your assigned host. Nudge uses agent_id and a precise instruction; '
    'retry, cancel, and interrupt require the exact job_id.', {
        'action': {'type': 'string', 'enum': ['nudge', 'retry', 'cancel', 'interrupt']},
        'agent_id': S, 'job_id': S, 'reason': S}, ['action', 'reason'])
MAINTENANCE_TOOLS = [
    tool('wm_maintenance_status', 'Read your task, all revision verdicts, and its private maintenance room.', {}),
    tool('wm_maintenance_note', 'Post an update to the maintenance room for Butler, Seeker, and Hunter.',
         {'text': S}, ['text']),
    tool('wm_maintenance_submit', 'Seeker: seal the current feature worktree and request Hunter startup review and merge.',
         {'summary': S}, ['summary']),
    tool('wm_maintenance_review', 'Hunter: approve or reject the exact revision you reviewed. '
         'Record the startup check and any risks that could stop Wingman. Approval authorizes merging and deploying the sealed revision.',
         {'digest': S, 'decision': {'type': 'string', 'enum': ['approve', 'reject']}, 'evidence': S},
         ['digest', 'decision', 'evidence']),
]


def telegram_chunks(text, limit=3500):
    # Telegram counts UTF-16 units. Reserve room for splitting on paragraph boundaries.
    chunks = []
    while text:
        units, end = 0, 0
        for char in text:
            size = 2 if ord(char) > 0xFFFF else 1
            if units + size > limit:
                break
            units += size
            end += 1
        if end < len(text):
            boundary = text.rfind('\n', 0, end)
            if boundary > end // 2:
                end = boundary + 1
        chunks.append(text[:end])
        text = text[end:]
    return chunks


class ToolService:
    def __init__(self, store):
        self.s = store

    def call(self, call_id, agent_id, name, args, *, prepared=None):
        s = self.s
        with s.tx():
            old = s.one('select * from tool_calls where call_id=?', (call_id,))
            if old:
                if old['agent_id'] != agent_id or old['name'] != name:
                    raise ValueError('Tool call identity mismatch')
                return json.loads(old['result'])
            agent = s.one('select * from agents where id=?', (agent_id,))
            if not agent:
                raise ValueError('Unknown calling agent')
            result = self._dispatch(agent, name, args, prepared)
            s.execute('insert into tool_calls values(?,?,?,?,?)',
                      (call_id, agent_id, name, dumps(result), time.time()))
            s.event('tool.' + name, {'call_id': call_id}, agent_id, args.get('project_id') or agent['project_id'])
        if (name in {'wm_status', 'wm_corporate_read', 'wm_corporate_intervene'}
                or name.startswith('wm_maintenance_')
                or (name == 'wm_message' and (args.get('target') or '').startswith(('Seeker', 'Maintenance@', 'CorporateFixer')))
                or (name == 'wm_document' and args.get('action') in {'read', 'list'})):
            return result
        try:
            s.project_files()
        except OSError as exc:
            s.event('projection.error', {'error': str(exc)}, agent_id)
            # Canonical mutation committed: retries return the same result; startup retries the mirror.
            result = {**result, 'projection_warning': str(exc)} if isinstance(result, dict) else result
        return result

    def corporate_read(self, args):
        tables = {
            'projects': ('projects r', 'r.id', 'r.*', 'r.created, r.id'),
            'tickets': ('tickets r', 'r.project_id', 'r.*', 'r.created, r.id'),
            'comments': ('comments r join tickets t on t.id=r.ticket_id', 't.project_id', 'r.*', 'r.id'),
            'messages': ('messages r', 'r.project_id', 'r.*', 'r.id'),
            'agents': ('agents r', 'r.project_id', 'r.*', 'r.id'),
            'jobs': ('jobs r', 'r.project_id', 'r.*', 'r.created, r.id'),
            'questions': ('questions r', 'r.project_id', 'r.*', 'r.created, r.id'),
            'documents': ('documents r', 'r.project_id', 'r.project_id,r.path,r.version,r.author,r.updated', 'r.updated, r.path'),
            'telegram_inbox': ('telegram_updates r', None, 'r.id,r.created,json_extract(r.payload,\'$.message.text\') text', 'r.id'),
            'telegram_outbox': ('outbox r', None, 'r.id,r.text,r.state,r.created,r.sent_at', 'r.created,r.id'),
        }
        collection = args['collection']
        if collection not in tables:
            raise ValueError('Unknown CorporateFixer collection')
        table, project_col, columns, order = tables[collection]
        limit, offset = args.get('limit', 20), args.get('offset', 0)
        if not isinstance(limit, int) or not 1 <= limit <= 50 or not isinstance(offset, int) or offset < 0:
            raise ValueError('Use limit 1–50 and nonnegative offset')
        filters, values = [], []
        if collection == 'telegram_inbox':
            filters.append("r.accepted=1 and json_extract(r.payload,'$.message.from.id')=?")
            values.append(self.s.meta('telegram_user_id'))
        if collection == 'telegram_outbox':
            filters.append('r.chat_id=?')
            values.append(self.s.meta('chat_id'))
        if collection == 'jobs':
            filters.append("r.kind not like 'maintenance_%'")
        if collection == 'agents':
            filters.append("r.role not in ('Seeker','Hunter')")
        if args.get('project_id'):
            if not project_col:
                raise ValueError('This collection does not belong to a project')
            filters.append(project_col + '=?')
            values.append(args['project_id'])
        if args.get('room'):
            if collection != 'messages' or args['room'] not in {'Room1', 'Room2'}:
                raise ValueError('Room applies only to messages')
            filters.append('r.room=?')
            values.append(args['room'])
        if args.get('path'):
            if collection != 'documents' or not args.get('project_id'):
                raise ValueError('A document path requires its project ID')
            filters.append('r.path=?')
            values.append(args['path'])
            columns = 'r.*'
        where = ' where ' + ' and '.join(filters) if filters else ''
        rows = self.s.rows(f'select {columns} from {table}{where} order by {order} desc limit ? offset ?',
                           (*values, limit + 1, offset))
        return {'records': rows[:limit], 'next_offset': offset + limit if len(rows) > limit else None}

    def corporate_intervene(self, actor, args):
        s = self.s
        origin, human = s.operator_job(actor['id'], 'corporate')
        action, reason = args['action'], args['reason']
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 6000:
            raise ValueError('Describe the specific authorized intervention')
        job = None if action == 'nudge' else s.one('select * from jobs where id=?', (args.get('job_id'),))
        if action != 'nudge' and not job:
            raise ValueError('Use the exact team job ID')
        target = s.one('select * from agents where id=?', (job['agent_id'] if job else args.get('agent_id'),))
        if not target or target['role'] not in (MASTER_ROLES - {'Butler'}) | WORKERS:
            raise ValueError('Only project team agents may be intervened with')
        if target['host_id'] != actor['host_id']:
            raise ValueError('Have Butler dispatch CorporateFixer on the target agent’s execution host')
        if action == 'nudge':
            result = s.enqueue(target['id'], dumps({'source': 'authorized_operator_intervention',
                'request': human['request'], 'instruction': reason}), target['project_id'], 'corporate_nudge',
                f"corporate-nudge:{origin['id']}:{target['id']}")
            return {'job_id': result['id'], 'state': result['state']}
        if action == 'retry' and job['state'] in {'failed', 'cancelled'}:
            s.execute("""update jobs set state='queued',error=null,finished=null,turn_id=null,attempts=0,
                        body=body||? where id=?""",
                      ('\n[Operator-authorized retry; verify prior effects first] ' + reason, job['id']))
            return {'job_id': job['id'], 'state': 'queued'}
        if action == 'cancel' and job['state'] == 'queued':
            s.execute("update jobs set state='cancelled',error=?,finished=? where id=?", (reason, time.time(), job['id']))
            return {'job_id': job['id'], 'state': 'cancelled'}
        if action == 'interrupt' and job['state'] == 'running' and job['turn_id'] and target['thread_id']:
            s.execute("""insert or ignore into job_interrupts(id,job_id,thread_id,turn_id,host_id,actor,state,reason,created)
                values(?,?,?,?,?,?,'pending',?,?)""",
                (uid('INT'), job['id'], target['thread_id'], job['turn_id'], target['host_id'], actor['id'], reason, time.time()))
            return s.one('select id,job_id,state from job_interrupts where job_id=? and turn_id=?',
                         (job['id'], job['turn_id']))
        raise ValueError('That intervention does not apply to the current job state')

    def scope(self, agent, project_id):
        if not self.s.one('select id from projects where id=?', (project_id,)):
            raise ValueError('Unknown project')
        if agent['project_id'] and project_id != agent['project_id']:
            raise ValueError('Agent cannot mutate another project')
        return project_id

    def require(self, agent, roles):
        if agent['role'] not in roles:
            raise ValueError('Operation is not allowed for this role')

    def _dispatch(self, actor, name, a, prepared=None):
        s, role, aid = self.s, actor['role'], actor['id']
        pid = a.get('project_id') or actor['project_id']
        maintenance = Maintenance(s)
        if role in MAINTAINERS or name.startswith('wm_maintenance_'):
            self.require(actor, MAINTAINERS)
            current = maintenance.active(aid)
            if name == 'wm_maintenance_status':
                return maintenance.board(current['id'])
            if name == 'wm_maintenance_note':
                return maintenance.note(current['id'], aid, a['text'])
            if name == 'wm_maintenance_submit':
                self.require(actor, {'Seeker'})
                if prepared is None:
                    raise ValueError('The coordinator must seal the source snapshot')
                return maintenance.submit(current, prepared, a['summary'])
            if name == 'wm_maintenance_review':
                self.require(actor, {'Hunter'})
                if a['decision'] == 'approve' and prepared != a['digest']:
                    raise ValueError('The reviewed source must match the sealed revision')
                return maintenance.review(current, a['digest'], a['decision'], a['evidence'])
            raise ValueError('Maintenance agents use only the separate board and room')
        if role == 'CorporateFixer' and name not in {'wm_status', 'wm_corporate_read', 'wm_corporate_intervene'}:
            raise ValueError('CorporateFixer has no project or room mutation tools')
        if name == 'wm_corporate_intervene':
            self.require(actor, {'CorporateFixer'})
            return self.corporate_intervene(actor, a)
        if name == 'wm_corporate_read':
            self.require(actor, {'CorporateFixer'})
            return self.corporate_read(a)
        if name == 'wm_status':
            state = s.snapshot(pid)
            for item in state['projects']:
                host = state['hosts'].get(item['host_id'], {'root': str(s.root)})
                item['execution_workspace'] = host['root'].rstrip('/') + '/' + item['id']
            # Exclude verbose provider and Telegram data from every model context.
            if role not in {'Butler', 'CorporateFixer'}:
                state['agents'] = [entry for entry in state['agents'] if entry['role'] != 'CorporateFixer']
                state['jobs'] = [entry for entry in state['jobs'] if not entry['kind'].startswith('corporate')]
            if role != 'Butler':
                state['agents'] = [entry for entry in state['agents'] if entry['role'] not in MAINTAINERS]
                state['jobs'] = [entry for entry in state['jobs'] if entry['kind'] not in PRIVATE_KIND]
            else:
                state['maintenance'] = maintenance.board()
            state['agent_runtime_presets'] = {aid: value for aid, value in s.meta('agent_runtime_presets', {}).items()
                                               if not actor['project_id'] or aid.startswith(actor['project_id'] + '/')}
            return {k: v for k, v in state.items() if k not in {'outbox', 'events'}}
        if name == 'wm_project_create':
            self.require(actor, {'ProjectMaster'})
            return s.create_project(a['slug'], a['name'], a['request'], a['chat_id'], a.get('host_id'))
        if name == 'wm_project_update':
            self.require(actor, MASTER_ROLES - {'Butler'})
            self.scope(actor, pid)
            status = a['status']
            if status not in {'discovery', 'awaiting_user', 'planning', 'building', 'testing', 'completed', 'blocked'}:
                raise ValueError('Unknown project status')
            if status == 'completed':
                self.require(actor, {'ProductMaster'})
                tickets = s.rows('select * from tickets where project_id=?', (pid,))
                if not tickets or any(t['status'] != 'done' for t in tickets):
                    raise ValueError('All implementation and verification tickets must be done')
                if not any(t['role'] == 'TestMaster' and t['evidence'] for t in tickets):
                    raise ValueError('TestMaster evidence is required')
                if s.one("select id from questions where project_id=? and status='open'", (pid,)):
                    raise ValueError('Resolve human questions first')
            s.execute('update projects set status=?,summary=?,updated=? where id=?', (status, a['summary'], time.time(), pid))
            return s.one('select * from projects where id=?', (pid,))
        if name == 'wm_document':
            self.scope(actor, pid)
            if a['action'] == 'list':
                return {'documents': s.rows('select path,version,author,updated from documents where project_id=?', (pid,))}
            path = a['path']
            s.document_path(pid, path)
            if a['action'] == 'read':
                row = s.one('select * from documents where project_id=? and path=?', (pid, path))
                return row or {'path': path, 'version': 0, 'content': '', 'exists': False}
            self.require(actor, {'ProductMaster', 'TechMaster'} | WORKERS)
            return s.write_document(pid, path, a['content'], aid, a['expected_version'])
        if name == 'wm_message':
            target = a.get('target') or ''
            if target == 'Seeker' or target.startswith('Maintenance@'):
                self.require(actor, {'Butler'})
                if pid is not None:
                    raise ValueError('Wingman maintenance cannot be assigned to a product project')
                if target == 'Seeker':
                    incoming, human = s.operator_job(aid, 'telegram')
                    return maintenance.dispatch(incoming['id'], human['text'], a['body'])
                task_id = target.partition('@')[2]
                if not s.one('select id from maintenance_tasks where id=?', (task_id,)):
                    raise ValueError('Unknown maintenance task')
                return maintenance.note(task_id, aid, a['body'])
            if target == 'CorporateFixer' or target.startswith('CorporateFixer@'):
                self.require(actor, {'Butler'})
                if pid is not None:
                    raise ValueError('CorporateFixer cannot be assigned to a project')
                host_id = target.partition('@')[2] or 'mac'
                host = s.meta('execution_hosts', {}).get(host_id)
                if host is None:
                    raise ValueError('Unknown CorporateFixer execution host')
                incoming, human = s.operator_job(aid, 'telegram')
                fixer = s.corporate_agent(host_id)
                body = dumps({'source': 'authorized_human_telegram', 'request': human['text'],
                              'chat_id': human['chat_id'], 'assigned_host': host_id, 'host_scope': a['body']})
                job = s.enqueue(fixer, body, kind='corporate',
                                dedupe=f"corporate:{incoming['id']}:{host_id}")
                return {'job_id': job['id'], 'host_id': host_id, 'host_online': host['online'],
                        'delivery': 'private', 'state': job['state']}
            if pid:
                self.scope(actor, pid)
            room = a['room']
            if room == 'Room1':
                self.require(actor, MASTER_ROLES)
            target = a.get('target')
            if target:
                if target not in {'Butler', 'ProjectMaster'} and '/' not in target:
                    target = f'{pid}/{target}/1'
                recipient = s.one('select * from agents where id=?', (target,))
                if not recipient:
                    raise ValueError('Unknown recipient; use wm_status or wm_spawn')
                if actor['project_id'] and recipient['project_id'] not in {None, pid}:
                    raise ValueError('Cross-project recipient is not allowed')
                if room == 'Room1' and recipient['role'] not in MASTER_ROLES:
                    raise ValueError('Workers participate in Room2')
                if room == 'Room2' and (role in {'Butler', 'ProjectMaster'} or recipient['role'] in {'Butler', 'ProjectMaster'}):
                    raise ValueError('Organization masters communicate in Room1')
                if target == aid:
                    raise ValueError('Do not send a wakeup to yourself')
            return s.message(aid, a['body'], pid, target, room)
        if name == 'wm_question':
            self.require(actor, {'ProductMaster', 'TechMaster'})
            self.scope(actor, pid)
            # Same pending question body is a logical duplicate even if model retries with a new call ID.
            old = s.one("select * from questions where owner=? and body=? and status='open'", (aid, a['questions']))
            if old:
                return old
            qid = uid('Q')
            s.execute('insert into questions(id,project_id,owner,context,body,created) values(?,?,?,?,?,?)',
                      (qid, pid, aid, a['context'], a['questions'], time.time()))
            s.execute("update projects set status='awaiting_user',updated=? where id=?", (time.time(), pid))
            s.message(aid, f'Human clarification required: {qid}\nAssessment context: {a["context"]}\n\n{a["questions"]}\n'
                      'Read the persisted question, send to the human with wm_telegram(question_id), then wait for their actual answer.',
                      pid, 'Butler', 'Room1')
            return s.one('select * from questions where id=?', (qid,))
        if name == 'wm_question_answer':
            self.require(actor, {'Butler'})
            q = s.one('select * from questions where id=?', (a['question_id'],))
            if not q:
                raise ValueError('Unknown question')
            if q['status'] == 'answered' and q['answer'] == a['answer']:
                return q
            answer = (q['answer'] + '\n\n' if q['answer'] else '') + a['answer']
            s.execute("update questions set status='answered',answer=?,answered=? where id=?", (answer, time.time(), q['id']))
            if not s.one("select id from questions where project_id=? and status='open'", (q['project_id'],)):
                owner = s.one('select role from agents where id=?', (q['owner'],))
                resume = 'planning' if owner['role'] == 'TechMaster' else 'discovery'
                s.execute("update projects set status=?,updated=? where id=? and status='awaiting_user'",
                          (resume, time.time(), q['project_id']))
            s.message(aid, f'Actual human response to {q["id"]}:\n{a["answer"]}\n'
                      'Assess remaining material unknowns. Proceed with scope/implementation if ready, or ask a targeted follow-up.',
                      q['project_id'], q['owner'], 'Room1')
            return {'question_id': q['id'], 'status': 'answered', 'delivered_to': q['owner']}
        if name == 'wm_telegram':
            self.require(actor, {'Butler'})
            chat = s.meta('chat_id')
            if chat is None or int(chat) != int(a['chat_id']):
                raise ValueError('Only the bound authorized Telegram chat may receive messages')
            qid = a.get('question_id')
            if qid and not s.one('select id from questions where id=?', (qid,)):
                raise ValueError('Unknown question ID')
            if not a['text'].strip():
                raise ValueError('Empty Telegram message')
            ids = []
            for text in telegram_chunks(a['text']):
                oid = uid('out')
                s.execute('insert into outbox(id,chat_id,text,question_id,created) values(?,?,?,?,?)',
                          (oid, chat, text, qid, time.time()))
                ids.append(oid)
            return {'outbox_ids': ids, 'state': 'pending'}
        if name == 'wm_engine_models':
            self.require(actor, {'TechMaster', 'ProjectMaster'})
            self.scope(actor, pid)
            if prepared is None:
                raise ValueError('OpenCode catalog requires the owned runtime transport')
            return prepared
        if name == 'wm_spawn':
            self.require(actor, {'TechMaster', 'ProjectMaster'})
            self.scope(actor, pid)
            if a['role'] not in WORKERS:
                raise ValueError('Only specialist workers can have multiple instances')
            target = s.agent(a['role'], pid, a['instance'])
            preset = s.meta('agent_runtime_presets', {}).get(target['id'], {})
            a = {**preset, **a}
            engine = a.get('engine', 'codex')
            if engine not in {'codex', 'opencode', 'claude'}:
                raise ValueError('Unknown agent engine')
            if engine == 'opencode' and (not a.get('model') or '/' not in a['model'] or not a.get('effort')):
                raise ValueError('OpenCode requires exact provider/model and reasoning variant')
            if engine == 'claude' and a.get('effort') is not None:
                raise ValueError('Claude effort selection is unsupported by this adapter')
            if engine == 'claude' and 'model' in a and (not isinstance(a['model'], str) or not a['model'].strip()):
                raise ValueError('Claude model must be a nonempty model name or omitted')
            selection = (engine, a.get('model'), a.get('effort'))
            current = (target['engine'], target['model'], target['effort'])
            if selection != current:
                if target['thread_id'] or s.one('select id from jobs where agent_id=?', (target['id'],)):
                    raise ValueError('Existing agent engine/model is immutable; create a new named instance')
                s.execute('update agents set engine=?,model=?,effort=? where id=?', (*selection, target['id']))
            return s.one('select * from agents where id=?', (target['id'],))
        if name == 'wm_ticket_create':
            self.require(actor, {'TechMaster'})
            self.scope(actor, pid)
            if a['role'] not in WORKERS:
                raise ValueError('Ticket role must be a specialist')
            if not re.fullmatch(r'[A-Za-z0-9-]{1,48}', a['key']):
                raise ValueError('Invalid stable ticket key')
            old = s.one('select * from tickets where project_id=? and key=?', (pid, a['key']))
            if old:
                return old
            deps = []
            for dep in a['dependencies']:
                row = s.one('select id from tickets where project_id=? and (id=? or key=?)', (pid, dep, dep))
                if not row:
                    raise ValueError(f'Create dependency {dep} before this ticket')
                deps.append(row['id'])
            paths = []
            for path in a['paths']:
                p = PurePosixPath(path)
                if p.is_absolute() or '..' in p.parts or not p.parts or str(p) == '.':
                    raise ValueError('Owned paths must be relative non-root paths')
                paths.append(str(p).rstrip('/'))
            now, tid = time.time(), uid('T')
            s.execute('''insert into tickets(id,project_id,key,title,role,description,acceptance,deps,paths,created,updated)
                         values(?,?,?,?,?,?,?,?,?,?,?)''',
                      (tid, pid, a['key'], a['title'], a['role'], a['description'], a['acceptance'], dumps(deps), dumps(paths), now, now))
            return s.one('select * from tickets where id=?', (tid,))
        if name in {'wm_ticket_dispatch', 'wm_ticket_update'}:
            ticket = s.one('select * from tickets where id=?', (a['ticket_id'],))
            if not ticket:
                raise ValueError('Unknown ticket ID')
            pid = self.scope(actor, ticket['project_id'])
            if name == 'wm_ticket_dispatch':
                self.require(actor, {'TechMaster'})
                if ticket['status'] != 'todo':
                    raise ValueError('Only todo tickets may be dispatched; return revisions to todo first')
                for dep in json.loads(ticket['deps']):
                    row = s.one('select status from tickets where id=?', (dep,))
                    if row['status'] != 'done':
                        raise ValueError(f'Dependency {dep} is not done')
                active = s.rows("select * from tickets where project_id=? and status in ('queued','in_progress')", (pid,))
                for other in active:
                    for p in json.loads(ticket['paths']):
                        for q in json.loads(other['paths']):
                            if p == q or p.startswith(q + '/') or q.startswith(p + '/'):
                                raise ValueError(f'Owned path overlaps active ticket {other["id"]}: {p}')
                worker = s.one('select * from agents where id=?', (a['agent_id'],)) if a.get('agent_id') else s.agent(ticket['role'], pid)
                if not worker or worker['role'] != ticket['role'] or worker['project_id'] != pid:
                    raise ValueError('Assignee role/project mismatch')
                s.execute("update tickets set status='queued',assignee=?,updated=? where id=?", (worker['id'], time.time(), ticket['id']))
                s.execute("update projects set status=?,updated=? where id=?", ('testing' if ticket['role'] == 'TestMaster' else 'building', time.time(), pid))
                s.message(aid, 'Assigned ticket:\n' + dumps(ticket) + '\nRead directives, mark in_progress, implement/verify within owned paths, '
                          'then mark review with reproducible evidence, or blocked with a precise reason.', pid, worker['id'], 'Room2')
                return s.one('select * from tickets where id=?', (ticket['id'],))
            status = a['status']
            if role == 'TechMaster':
                if status not in {'todo', 'done', 'blocked'}:
                    raise ValueError('TechMaster accepts done, returns todo, or marks blocked')
                if status == 'done' and (ticket['status'] != 'review' or not a.get('evidence')):
                    raise ValueError('Acceptance requires a reviewed ticket and evidence')
            else:
                if ticket['assignee'] != aid or role not in WORKERS:
                    raise ValueError('Only the assigned worker or TechMaster may update this ticket')
                if status not in {'in_progress', 'review', 'blocked'}:
                    raise ValueError('Worker may set in_progress, review or blocked')
                allowed = {'queued': {'in_progress', 'blocked'}, 'in_progress': {'review', 'blocked'},
                           'blocked': {'in_progress', 'review'}, 'review': set()}
                if status not in allowed.get(ticket['status'], set()):
                    raise ValueError('Invalid ticket state transition')
                if status == 'review' and not a.get('evidence'):
                    raise ValueError('Review requires reproducible evidence')
            evidence = a.get('evidence', ticket['evidence'])
            s.execute('update tickets set status=?,evidence=?,updated=? where id=?', (status, evidence, time.time(), ticket['id']))
            s.execute('insert into comments(ticket_id,author,body,created) values(?,?,?,?)',
                      (ticket['id'], aid, a['comment'], time.time()))
            target = f'{pid}/TechMaster/1' if role in WORKERS and status in {'review', 'blocked'} else None
            s.message(aid, f'Ticket {ticket["id"]} ({ticket["key"]}) → {status}\n{a["comment"]}\nEvidence: {evidence}', pid, target, 'Room2')
            if status == 'todo':
                s.execute('update tickets set assignee=null where id=?', (ticket['id'],))
            return s.one('select * from tickets where id=?', (ticket['id'],))
        raise ValueError('Unknown Wingman tool')
