"""Pin an execution profile to an owned conversation, independently of its role."""
from dataclasses import dataclass
from wingman.agents.catalog import Selection


@dataclass(frozen=True)
class Policy:
    runtime: str
    backend: str
    model: str
    effort: str


def policy(config, name, runtime=None, journal=None):
    selection = config.components.selection(journal, name) if journal else config.components.agents.require(name)
    selected = runtime or selection.runtime
    config.components.agents.require(name).allow.check(
        Selection(
            runtime=selected, capabilities=list(selection.capabilities), memories=list(selection.memories)))
    profile = config.components.runtimes.profiles[selected]
    return Policy(selected, profile.backend, profile.model, profile.effort)


def bind_policy(config, journal, session_key, name, runtime=None):
    stored = journal.get('session-policy:' + session_key)
    if stored:
        if runtime and runtime != stored['runtime']:
            raise ValueError('Runtime cannot change within a conversation; start a new conversation')
        return Policy(**stored)
    selected = policy(config, name, runtime, journal)
    journal.set('session-policy:' + session_key, vars(selected))
    return selected
