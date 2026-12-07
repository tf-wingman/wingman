"""Packaged choices for planning a harness profile on any deployment."""

import json
from functools import cache
from importlib.resources import files

from wingman_wire.models import WireModel


class SupportedSetting(WireModel):
    model: str
    efforts: list[str]


class CodingTool(WireModel):
    connector: str
    name: str
    models: list[SupportedSetting]


@cache
def model_catalog() -> dict[str, CodingTool]:
    data = json.loads(files(__package__).joinpath("model_catalog.json").read_text(encoding="utf-8"))
    return {
        connector: CodingTool(
            connector=connector,
            name=tool["name"],
            models=[
                SupportedSetting(model=model, efforts=efforts)
                for model, efforts in tool["models"].items()
            ],
        )
        for connector, tool in data.items()
    }
