"""One owned, local Codex session, with durable thread identity and tools."""
import asyncio
import json
import time
from pathlib import Path

from wingman.agents.codex import Codex
from wingman.agents.opencode import OpenCode
from wingman.agents.policy import bind_policy


def session_directory(journal, session_key, requested):
    """An existing runtime thread retains its original working directory."""
    prior = journal.get('thread:' + session_key)
    binding = journal.get('thread-directory:' + session_key)
    if prior and binding and binding['thread_id'] == prior:
        directory = Path(binding['cwd'])
        if not directory.is_absolute():
            raise ValueError('Stored session directory must be absolute')
        return directory
    return requested


def tool(name, description, properties, required=()):
    return {'type': 'function', 'name': name, 'description': description,
            'inputSchema': {'type': 'object', 'properties': properties, 'required': list(required),
                            'additionalProperties': False}}


TOOLS = [
    tool('wm_cluster', 'Optional fleet lookup. Returns reachable node names (node IDs) only by default. '
         'Set details=true for coordination metadata and basic telemetry; this does not run host diagnostics.',
         {'details': {'type': 'boolean', 'description': 'Include the current coordination view instead of names only.'}}),
    tool('wm_projects', 'List/get/create canonical projects in the task service. Create data needs id, name, objective; repository_url is optional. Actor is bound automatically.',
         {'operation': {'type': 'string', 'enum': ['list', 'get', 'create']},
          'project_id': {'type': 'string'}, 'data': {'type': 'object'}}, ['operation']),
    tool('wm_tasks', 'Manage canonical tasks. Call schema before create. Actor is bound automatically. Update data may contain status, progress, done_criteria, test_cases, assignee. List filters: project_id, status, role, assignee. Get a fresh task before editing evidence.',
         {'operation': {'type': 'string', 'enum': ['schema', 'list', 'get', 'create', 'update', 'recover']},
          'task_id': {'type': 'string'}, 'data': {'type': 'object'}}, ['operation']),
    tool('wm_documents', 'Store shared, non-project notes in Tasks. Project specifications and notes belong in their project repository. Create data needs id, title and body; update data needs changed fields. Actor and versions are bound automatically.',
         {'operation': {'type': 'string', 'enum': ['list', 'get', 'create', 'update']},
          'document_id': {'type': 'string'}, 'data': {'type': 'object'}}, ['operation']),
    tool('wm_files', 'List/get shared managed attachments, or upload a file relative to your current working directory. Project artifacts stay in the project repository. Actor is bound automatically.',
         {'operation': {'type': 'string', 'enum': ['list', 'get', 'upload']},
          'file_id': {'type': 'string'}, 'path': {'type': 'string'}, 'document_id': {'type': 'string'}}, ['operation']),
    tool('wm_dispatch', 'Ask the leader to execute a task on a reachable node. Choose a supported planning, execution, repair or research role. '
         'Dispatch task agents here instead of launching coding-agent subprocesses locally or over SSH. '
         'This does not prohibit ordinary authorized read-only SSH inspection.',
         {'task_id': {'type': 'string'}, 'node_id': {'type': 'string'},
          'agent_name': {'type': 'string', 'enum': ['ProductMaster', 'TechMaster', 'Worker', 'CorporateFixer', 'Seeker', 'Hunter']},
          'backend': {'type': 'string', 'enum': ['opencode', 'codex']}},
         ['task_id', 'node_id', 'agent_name']),
]


def charter(identity, role, cwd, task_url, excluded_paths=(), *, project_root):
    common = f'''You are {identity}, the {role} Wingman agent.
Your current working directory is {cwd}.
The configured project root on this host is {project_root}.
These paths serve different purposes: a private agent working directory is not
the project root. An empty private directory does not mean there are no projects.
When asked for the project workspace path, report the configured project root;
identify your current working directory separately if relevant.
Canonical project/task state belongs to the task service at {task_url}; use wm_* tools.
Never directly edit the Tasks database, Wingman source, authentication files or credentials.
Keep real host addresses, account names, private paths and deployment details in
ignored local configuration. Committed product files must use generic examples;
actual delivery URLs and machine details belong in canonical task evidence or
ignored local runbooks. Never commit credentials.
All tool writes bind your identity. Every task step and tool action is attributed.
Keep product source and normal work in the configured project workspace, never
another account's files. For authorized delivery you may install project-owned
definitions in your own account's standard user-service directory. Preserve
unrelated services and keep real deployment values out of committed source.
On Linux use an independent user systemd unit for a long-lived delivered server:
start_new_session alone does not escape Wingman's systemd control group. On macOS
use a project-owned LaunchAgent. Never weaken Wingman's own supervisor cleanup.
Local excluded paths (never probe, read, write, traverse or follow links into them):
{json.dumps(list(excluded_paths))}
Use uv only to prepare Python environments; run Python programs with their Python interpreter.
Use the user's nvm and rustup toolchains and each project's version requirements.
Keep project-specific technical specifications, notes, builds, development files and
runtime data inside that project's repository directory. Store shared/non-project
notes with wm_documents and shared attachments with wm_files, not local scratch files.
Never create non-project directories or files at the project workspace root.
Do not spawn nested coding agents or hidden workers. Dispatch through wm_dispatch.
Use stable project/task IDs, actual dependencies and explicit done_criteria/test_cases.
A completed turn is not completed work. Report reproducible test evidence for each criterion.
Run all author-verifiable checks before submitting for review. Explicitly identify
any reviewer-only checks still pending, such as receipt or post-session survival;
they may be completed during review. Fix known failing tests before submission.
Completion always requires passing evidence for every criterion and test.
Wingman automatically assigns submitted tasks to their designated reviewer when
the task has a reviewer identity, otherwise to a different role on the assignee's
host. Set reviewer to a reachable agent on another host when independent remote
artifact checks are required. Publish exact artifact URLs and checksums in task
evidence for that reviewer. Use this stage; do not create separate review-only
tasks for routine acceptance. Create downstream tasks with depends_on pointing to
the planning tasks that must be accepted first. The scheduler dispatches ready tasks.
Embed the complete handoff context in each task description; another host cannot
read your local planning files. Acceptance requirements are immutable during execution;
create a follow-up task when requirements change rather than erasing existing history.
After a handoff, end the turn; do not poll or sleep waiting for another agent.
If blocked, update the task to blocked with the exact reason. Never invent task state.
'''
    if role == 'Butler':
        return common + '''You converse directly with the human in web chat. Be concise and useful.
Your current working directory is private coordinator state, not a project repository.
When the human names an existing project, inspect the configured project root's
immediate project directories and the matching repository's README, AGENTS.md and
relevant specifications before asking for its location or claiming it is missing.
Respect excluded paths and do not traverse symlinks outside the project root.
Tasks records are not a complete inventory of existing local repositories.
Use the verified repository directory name as its project ID when registering an
existing project in Tasks, since task execution uses <project root>/<project ID>.
Do not relocate or duplicate an existing repository merely to register it.
For a build request, create a project and a ProductMaster planning task with the full request,
then dispatch it. Answer project status questions from the task service. You may ask the human
clarifying questions in your final response. Don't implement products in your own workspace.
wm_cluster is optional; choose tools appropriate to the human's request.
For authorized inspection and troubleshooting, use native runtime tools for
ordinary local commands or read-only SSH to configured fleet hosts under your
own account using existing access. This is separate from dispatching task agents;
do not launch coding runtimes or hidden workers over SSH. Fleet metadata is a
summary, not a limit on what can be inspected. When a lookup omits requested
information, investigate with the appropriate available tools before declaring
it unavailable. If an operation is blocked, report the actual attempted operation
and error rather than inferring a capability limit from missing metadata.
Check role and assignee before dispatching.
Never claim a product is delivered without independently reviewed test evidence and its URL.
'''
    if role == 'ProductMaster':
        return common + '''Clarify the requested product using the task's full context. Write a small,
concrete scope and create TechMaster tasks with acceptance criteria. Keep planning artifacts
in the project workspace and task records in the service. Make technical tasks depend
on acceptance of your planning task, then submit your planning evidence for review. For this
early prototype, make reasonable decisions for simple reversible mockup requests.
'''
    if role == 'TechMaster':
        return common + '''Break implementation into executable Worker tasks, define tests and
dependencies, and dispatch them. Review finished work by running checks independently before
marking another agent's task done. Include source location, run commands and actual URL.
Make implementation tasks depend on acceptance of your technical plan. Submit your own
planning evidence for the automatic independent review, then end the turn.
Use ordinary Git branches and explicit artifact handoffs when work spans machines.
'''
    if role in {'CorporateFixer', 'Seeker', 'Hunter'}:
        focus = {'CorporateFixer': 'Diagnose and repair the assigned operational or integration problem.',
                 'Seeker': 'Research the assigned question and report primary sources and evidence.',
                 'Hunter': 'Investigate and reproduce the assigned issue, then deliver a verified resolution.'}[role]
        return common + focus + '\nUse the canonical task evidence and independent review workflow.\n'
    return common + '''Implement the assigned task in this project directory. Run its tests and
update progress, criteria and test evidence through wm_tasks. When all checks pass, submit
review and stop. Keep any delivered web service running and include its URL and run commands.
'''


class AgentSession:
    def __init__(self, config, journal, identity, role, session_key, cwd, callback, on_step=None,
                 transport=None, backend=None, tools=None, instructions=None):
        self.config, self.journal, self.identity = config, journal, identity
        self.role, self.session_key = role, session_key
        self.cwd = session_directory(journal, session_key, cwd)
        self.callback, self.on_step = callback, on_step
        self.policy = bind_policy(config, journal, session_key, role, backend)
        self.transport = (transport or (OpenCode if self.policy.backend == 'opencode' else Codex))(
            config, self.event, self.request)
        self.tools = TOOLS if tools is None else tools
        self.instructions = instructions
        self.done = None
        self.messages = []
        self.turn_id = None

    async def event(self, message):
        method, params = message.get('method'), message.get('params', {})
        if method == 'item/completed':
            item = params['item']
            self.journal.set('activity:' + self.identity,
                             {'kind': item.get('type'), 'at': time.time(), 'actor': self.identity})
            if item.get('type') == 'agentMessage':
                self.messages.append(item)
            if self.on_step:
                await self.on_step(item)
        elif method == 'turn/completed' and self.done and not self.done.done():
            self.done.set_result(params['turn'])
        elif method == 'wingman/runtimeExited' and self.done and not self.done.done():
            self.done.set_exception(RuntimeError('Local agent transport exited; inspect work before retry'))

    async def request(self, message):
        params = message.get('params', {})
        if message['method'] == 'item/tool/call':
            try:
                arguments = params['arguments']
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                value = await self.callback(params['tool'], arguments)
                return {'success': True, 'contentItems': [{'type': 'inputText', 'text': json.dumps(value)}]}
            except Exception as exc:
                return {'success': False, 'contentItems': [{'type': 'inputText', 'text': str(exc)}]}
        if 'requestApproval' in message['method']:
            return {'decision': 'decline'}
        if message['method'] == 'item/tool/requestUserInput':
            return {'answers': {item['id']: {'answers': ['Ask the human in web chat; mark blocked and yield.']}
                                for item in params.get('questions', [])}}
        raise RuntimeError('Unsupported agent request: ' + message['method'])

    def save_thread(self, identifier):
        # Associate the directory with this exact ID before exposing the ID.
        # A stale binding for another thread must never redirect a new session.
        self.journal.set('thread-directory:' + self.session_key,
                         {'thread_id': identifier, 'cwd': str(self.cwd)})
        self.journal.set('thread:' + self.session_key, identifier)

    async def run(self, prompt):
        binding = self.journal.get('thread-directory:' + self.session_key)
        if (binding and binding['thread_id'] == self.journal.get('thread:' + self.session_key)
                and not self.cwd.is_dir()):
            raise ValueError('Original session working directory is missing; migrate it explicitly before resuming')
        self.cwd.mkdir(parents=True, exist_ok=True)
        try:
            await self.transport.start()
            instructions = self.instructions or charter(self.identity, self.role, self.cwd,
                                                        self.config.task_url, self.config.excluded_paths,
                                                        project_root=self.config.workspace)
            prior = self.journal.get('thread:' + self.session_key)
            if isinstance(self.transport, OpenCode):
                return await self.transport.run(self.cwd, prior, prompt, instructions, self.tools,
                    self.callback, self.policy.model, self.policy.effort,
                    self.save_thread)
            self.done = asyncio.get_running_loop().create_future()
            params = {'cwd': str(self.cwd), 'approvalPolicy': 'never', 'sandbox': 'danger-full-access',
                      'developerInstructions': instructions, 'model': self.policy.model}
            if prior:
                response = await self.transport.rpc('thread/resume', {**params, 'threadId': prior, 'excludeTurns': True})
            else:
                response = await self.transport.rpc('thread/start', {**params, 'dynamicTools': self.tools})
            thread_id = response['thread']['id']
            self.save_thread(thread_id)
            response = await self.transport.rpc('turn/start', {'threadId': thread_id,
                'effort': self.policy.effort, 'input': [{'type': 'text', 'text': prompt}]})
            self.turn_id = response['turn']['id']
            turn = await asyncio.wait_for(self.done, timeout=3600)
            if turn['status'] != 'completed':
                raise RuntimeError('Agent turn did not complete: ' + str(turn.get('error') or turn['status']))
            finals = [message['text'] for message in self.messages if message.get('phase') == 'final_answer']
            texts = finals or [message['text'] for message in self.messages]
            return '\n\n'.join(texts).strip() or 'The agent completed its turn without a text response.'
        finally:
            await self.transport.close()
