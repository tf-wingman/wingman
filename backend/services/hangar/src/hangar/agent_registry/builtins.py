"""Packaged built-in definitions, independent of the repository checkout."""

import json
from importlib.resources import files
from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.models import WireModel

BaseGroup = Literal["wingman", "coordinator", "project_manager", "drone", "direct"]


class SkillSetup(WireModel):
    name: str
    source: str
    command: str
    purpose: str


class BuiltinGroup(WireModel):
    id: UUID
    code: BaseGroup
    name: str
    description: str
    revision: int = Field(default=1, ge=1)


class BuiltinTemplate(WireModel):
    id: UUID
    harness_id: UUID
    code: str
    name: str
    revision: int = Field(ge=1)
    # Revision 2 gives built-in profiles role names while preserving old bindings.
    harness_revision: int = Field(default=2, ge=1)
    base_groups: list[BaseGroup] = Field(min_length=1)
    instructions: str = Field(min_length=1)
    default_model: str
    default_effort: str
    skill_setup: list[SkillSetup]


class BuiltinCatalog(WireModel):
    groups: list[BuiltinGroup]
    templates: list[BuiltinTemplate]

    def check_identity(self):
        ids = [group.id for group in self.groups]
        ids += [template.id for template in self.templates]
        ids += [template.harness_id for template in self.templates]
        if len(ids) != len(set(ids)):
            raise ValueError("Built-in catalog identities must be distinct")
        if len({group.code for group in self.groups}) != len(self.groups):
            raise ValueError("Built-in group responsibilities must be distinct")
        if len({template.code for template in self.templates}) != len(self.templates):
            raise ValueError("Built-in template codes must be distinct")
        responsibilities = {group.code for group in self.groups}
        for template in self.templates:
            if not set(template.base_groups) <= responsibilities:
                raise ValueError("A template references an unknown group responsibility")
        return self


def load_catalog() -> BuiltinCatalog:
    directory = files(__package__)
    groups = json.loads(directory.joinpath("builtin_groups.json").read_text())
    templates = []
    for path in sorted(
        directory.joinpath("builtin_templates").iterdir(), key=lambda path: path.name
    ):
        if path.name.endswith(".json"):
            template = BuiltinTemplate.model_validate_json(path.read_text())
            if template.code != path.name.removesuffix(".json"):
                raise ValueError("A built-in template filename must match its stable code")
            templates.append(template)
    return BuiltinCatalog(groups=groups, templates=templates).check_identity()
