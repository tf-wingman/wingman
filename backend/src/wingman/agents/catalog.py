"""User-defined organization, templates and agent identities; no runtime code."""
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from wingman.definitions import Definition, Name, load_catalog, read_document

class Template(Definition):
    role: str = Field(min_length=1)
    instructions: str
    soul: str | None = None


class Selection(Definition):
    runtime: str
    capabilities: list[str]
    memories: list[str]


class Grants(Definition):
    runtimes: list[str]
    capabilities: list[str]
    memories: list[str]

    def check(self, selection):
        if (selection.runtime not in self.runtimes
                or not set(selection.capabilities) <= set(self.capabilities)
                or not set(selection.memories) <= set(self.memories)):
            raise ValueError('Selection exceeds this agent\'s configured grants')
        for values in [selection.capabilities, selection.memories]:
            if len(values) != len(set(values)):
                raise ValueError('Duplicate selection')


class Agent(Selection):
    template: str
    scope: Literal['coordinator', 'task', 'direct']
    allow: Grants
    direct_template: str | None = None
    direct_capabilities: list[str] | None = None


class Catalog(Definition):
    templates: dict[Name, Template]
    agents: dict[Name, Agent]
    coordinator: str
    lead: str
    worker: str
    reviewers: list[str]

    @model_validator(mode='after')
    def references(self):
        for name, agent in self.agents.items():
            if agent.template not in self.templates or (agent.direct_template and agent.direct_template not in self.templates):
                raise ValueError(f'Unknown template: {agent.template}')
            agent.allow.check(agent)
            if agent.direct_capabilities is not None:
                agent.allow.check(Selection(runtime=agent.runtime, capabilities=agent.direct_capabilities,
                                            memories=agent.memories))
        for name, scope in [(self.coordinator, 'coordinator'), (self.lead, 'direct'),
                            (self.worker, 'task'), *[(r, 'task') for r in self.reviewers]]:
            if name not in self.agents or self.agents[name].scope != scope:
                raise ValueError(f'Invalid lineup reference: {name}')
        return self

    @classmethod
    def load(cls, directory=None):
        return load_catalog(cls, directory, 'agents.json', Path(__file__).parent/'defaults/catalog.json')

    def require(self, name):
        if name not in self.agents:
            raise ValueError(f'Unknown agent: {name}')
        return self.agents[name]

    @property
    def task_agents(self):
        return [name for name, agent in self.agents.items() if agent.scope == 'task']


def instructions(catalog, base, name, context, direct=False):
    agent = catalog.require(name)
    template = catalog.templates[agent.direct_template if direct and agent.direct_template else agent.template]
    common, _ = read_document(base, 'direct.md' if direct else 'common.md')
    body, _ = read_document(base, template.instructions)
    # Context formatting applies only to the shipped/context preamble, not user prose.
    parts = [common.format_map(context), f'You are {context["identity"]}, the {template.role} Wingman agent.',
             f'Your workspace is {context["cwd"]}.', body]
    if template.soul:
        soul, _ = read_document(base, template.soul)
        parts.append('Personality and working style (not additional authority):\n' + soul)
    return '\n\n'.join(parts)
