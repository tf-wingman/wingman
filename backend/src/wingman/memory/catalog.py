"""Named memory collections and their isolation boundaries."""
from pathlib import Path
from typing import Literal

from wingman.definitions import Definition, Name, load_catalog


class Collection(Definition):
    scope: Literal['agent', 'project', 'organization']

    def owner(self, agent_id, project_id=None):
        if self.scope == 'agent':
            return agent_id
        if self.scope == 'project':
            if not project_id:
                raise ValueError('Project memory requires a project-bound assignment')
            return project_id
        return 'organization'


class Catalog(Definition):
    collections: dict[Name, Collection]

    @classmethod
    def load(cls, directory=None):
        return load_catalog(cls, directory, 'memory.json', Path(__file__).with_name('defaults.json'))
