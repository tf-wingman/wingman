"""Runtime selection is immutable once a Wingman session is owned."""
from dataclasses import dataclass

from wingman.agents.roles import ROLES


@dataclass(frozen=True)
class Policy:
    backend: str
    model: str
    effort: str


def policy(config, role, backend=None):
    if role not in ROLES:
        raise ValueError('Unknown agent role')
    selected = backend or config.backend
    if selected not in {'codex', 'opencode'}:
        raise ValueError('Choose opencode or codex before starting the agent')
    sol = role in {'Wingman', 'ProductManager', 'TechnicalManager', 'Operator', 'ProjectManager'}
    return Policy(selected, config.model or ('gpt-6.1-sol' if sol else 'gpt-6.1-terra'),
                  'medium' if role in {'Wingman', 'ProductManager', 'TechnicalManager', 'ProjectManager'} else 'high')


def bind_policy(config, journal, session_key, role, backend=None):
    key = 'session-policy:' + session_key
    stored = journal.get(key)
    if stored:
        if backend and backend != stored['backend']:
            raise ValueError('Runtime cannot change after the agent starts; create a new thread')
        return Policy(**stored)
    # Pre-existing Codex sessions must keep their runtime.
    if journal.get('thread:' + session_key):
        if backend and backend != 'codex':
            raise ValueError('Existing Codex thread cannot switch runtime')
        backend = 'codex'
    selected = policy(config, role, backend)
    journal.set(key, vars(selected))
    return selected
