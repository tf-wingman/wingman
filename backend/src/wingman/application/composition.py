"""Resolve the four catalogs into a concrete, authorized agent configuration."""
from dataclasses import dataclass

from wingman.agents.catalog import Catalog as Agents, Selection, instructions
from wingman.capabilities.catalog import Catalog as Capabilities
from wingman.memory.catalog import Catalog as Memories
from wingman.runtimes.catalog import Catalog as Runtimes
from wingman.definitions import read_document


@dataclass
class Library:
    agents: Agents
    capabilities: Capabilities
    runtimes: Runtimes
    memory: Memories
    agent_base: object
    capability_base: object

    @classmethod
    def load(cls, directory=None):
        agents, agent_base = Agents.load(directory)
        capabilities, capability_base = Capabilities.load(directory)
        runtimes, _ = Runtimes.load(directory)
        memory, _ = Memories.load(directory)
        for agent in agents.agents.values():
            if (not set(agent.allow.runtimes) <= runtimes.profiles.keys()
                    or not set(agent.allow.capabilities) <= capabilities.bundles.keys()
                    or not set(agent.allow.memories) <= memory.collections.keys()):
                raise ValueError('Agent grants contain an unknown component reference')
        for template in agents.templates.values():
            read_document(agent_base, template.instructions)
            if template.soul:
                read_document(agent_base, template.soul)
        for filename in ['common.md', 'direct.md']:
            read_document(agent_base, filename)
        return cls(agents, capabilities, runtimes, memory, agent_base, capability_base)

    def selection(self, journal, name, override=None, key=None):
        definition = self.agents.require(name)
        values = Selection.model_validate(definition.model_dump(include={'runtime', 'capabilities', 'memories'}))
        stored = journal.get('agent-selection:' + (key or name))
        if stored:
            values = Selection.model_validate(stored)
        if override:
            values = Selection.model_validate({**values.model_dump(), **override})
        definition.allow.check(values)
        return values

    def select(self, journal, name, changes, key=None):
        selection = self.selection(journal, name, changes, key)
        journal.set('agent-selection:' + (key or name), selection.model_dump())
        return selection

    def instructions(self, name, context, direct=False):
        return instructions(self.agents, self.agent_base, name, context, direct)


def export_library(directory):
    """Copy the four shipped catalogs into an editable, private directory."""
    import shutil
    from pathlib import Path
    root = Path(__file__).parents[1]
    directory = Path(directory).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=False)
    for name in ['agents', 'capabilities', 'runtimes', 'memory']:
        source = root/name/('defaults/catalog.json' if name == 'agents' else 'defaults.json')
        shutil.copyfile(source, directory/(name + '.json'))
    for source in (root/'agents/defaults').glob('*.md'):
        shutil.copyfile(source, directory/source.name)
    return directory
