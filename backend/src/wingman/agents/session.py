"""One owned, local Codex session, with durable thread identity and tools."""
import asyncio
import json
import time
from pathlib import Path

from wingman.agents.codex import Codex
from wingman.agents.opencode import OpenCode
from wingman.agents.policy import bind_policy
from wingman.agents.roles import TASK_ROLES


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
    tool('wm_dispatch', 'Ask the leader to execute a task on a reachable node. Choose a supported planning, execution, repair or research role. No SSH or direct coding-agent subprocesses.',
         {'task_id': {'type': 'string'}, 'node_id': {'type': 'string'},
          'agent_name': {'type': 'string', 'enum': list(TASK_ROLES)},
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
Never directly edit the Formation database, Wingman or Formation source, authentication files or credentials.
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
    if role == 'Wingman':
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
For a delegated objective, create or locate its project and create a ProjectManager
coordination task containing the complete Commander request, constraints and reporting needs.
Dispatch that task; ProjectManager owns delivery follow-up, not you. You own overall
priorities, cross-project decisions, escalation to Commander and the consolidated response.
Answer status questions from Formation records. Do not claim delivery before independent
review has accepted the evidence. Report the actual deliverable location, not necessarily a URL.
You may ask Commander clarifying questions. Do not do specialist implementation yourself.
Check role and assignee before dispatching; wm_cluster is optional.
'''
    if role == 'ProjectManager':
        return common + '''Own delivery for the assigned objective: plan assignments, dependencies,
coverage, progress, blockers and handoffs. Keep Wingman informed through canonical task
progress and evidence. Escalate decisions that change scope or priority to Wingman/Commander.
Create ProductManager work to define scope and acceptance, then TechnicalManager work to
choose methods and execution tasks. Require accepted upstream plans before dependent work.
Coordinate execution and independent review; do not replace professional judgment or invent
completion. Reconcile delivery status across tasks and provide a consolidated handoff to Wingman.
Each turn must make a concrete assignment, decision, verification or status update, then yield.
Do not sleep or poll waiting for other agents, and do not mark delivery complete while
required downstream work or reviews remain outstanding.
'''
    if role == 'ProductManager':
        return common + '''Own what to produce, for whom and why. Define objectives, scope,
priorities, constraints and measurable acceptance criteria from Commander's request.
The deliverable may be software, financial analysis, legal review, research or marketing.
Identify missing inputs and human decisions. Do not substitute your own objectives.
Create TechnicalManager tasks with the full requirements and make them depend on acceptance
of your scope task. Record the plan in project artifacts and Formation, submit it for
independent review, and hand delivery coordination back to ProjectManager.
'''
    if role == 'TechnicalManager':
        return common + '''Own how to produce the deliverable correctly. Choose domain-appropriate
methods, professional standards, source requirements and quality checks, not only software
architecture. Break work into bounded Worker assignments with complete context and dependencies.
Include evidence gathering, production, adversarial challenge, independent verification and
synthesis where appropriate. A producer must not accept its own work. Set an explicit
independent reviewer when needed, especially for Worker-to-Worker review across hosts.
Make execution depend on acceptance of the method plan. Submit your plan for independent
review and hand delivery tracking to ProjectManager. Resolve substantive conflicts in findings.
For software, include implementation checks and reproducible run commands; for other work,
include traceable sources and domain-specific verification. Never fabricate evidence.
'''
    if role == 'Operator':
        return common + '''Diagnose fleet and agent-execution failures and perform only operational
interventions authorized by the assigned task. Preserve unrelated jobs, conversation history,
leases and attribution. Use available supported controls and report exact blockers when a
control is unavailable. You do not change Wingman or Formation source code, or bypass review.
Record the intervention, verification and remaining impact in Formation for independent review.
'''
    return common + '''Execute the assigned bounded work using the required domain expertise.
Your assignment may be research, analysis, writing, implementation, adversarial challenge,
independent review or synthesis. Follow its scope, methods and acceptance criteria. Preserve
source provenance, distinguish findings from assumptions and record reproducible evidence.
Update progress and verification through wm_tasks. Submit completed work for independent
review, then stop. For software delivery, include checks, source location and run commands.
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
