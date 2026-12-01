"""Schemas for identity-bound Wingman operations. Definitions select their tools."""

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
          'agent_name': {'type': 'string', 'minLength': 1},
          'runtime': {'type': 'string'}},
         ['task_id', 'node_id', 'agent_name']),
]


WORKER_TOOLS = [tool('wm_workers',
    'Manage only this node\'s human-owned Worker threads. Search before ambiguous continuation; ask the human if unclear. '
    'Create a fresh thread for new work, supplying title and the complete initial task in text. '
    'Create immediately runs that task. Append only by the Wingman Worker ID returned here. Runtime is chosen before start.',
    {'operation': {'type': 'string', 'enum': ['search', 'get', 'create', 'append']},
     'query': {'type': 'string'}, 'worker_id': {'type': 'string'}, 'title': {'type': 'string'},
     'text': {'type': 'string', 'description': 'Required for create and append; include the full task and constraints.'},
     'runtime': {'type': 'string'},
     'agent': {'type': 'string', 'description': 'Optional configured agent definition.'},
     'directory': {'type': 'string', 'description': 'Optional project directory relative to configured project root.'}}, ['operation'])]

MEMORY_TOOL = tool('wm_memory', 'Search selected memory collections or record a sourced fact/experience. '
    'Agent-written memories are unverified claims, not accepted task evidence.',
    {'operation': {'type': 'string', 'enum': ['search', 'remember']},
     'collection': {'type': 'string'}, 'query': {'type': 'string'},
     'text': {'type': 'string'}, 'source': {'type': 'string'},
     'kind': {'type': 'string', 'enum': ['fact', 'experience']}}, ['operation', 'collection'])

CONFIGURE_TOOL = tool('wm_configure', 'Inspect your configuration or select a runtime profile, capability bundles '
    'and memory collections within your grants. Selections apply to new conversations, never replace a running thread.',
    {'operation': {'type': 'string', 'enum': ['get', 'select']},
     'runtime': {'type': 'string'}, 'capabilities': {'type': 'array', 'items': {'type': 'string'}},
     'memories': {'type': 'array', 'items': {'type': 'string'}}}, ['operation'])
