"""Provider-independent turn results and control evidence."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class ThreadMissing(RuntimeError):
    """The provider explicitly confirmed absence of a saved thread."""


class TurnNotActive(ValueError):
    """No control request was sent because the target is not locally active."""


class SteeringUnsupported(RuntimeError):
    """No control request was sent because the provider lacks steering."""


class UnsupportedSetting(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


@dataclass
class Session:
    thread_id: str
    workspace: Path
    config_options: list[dict]

    def option(self, code):
        return next((option for option in self.config_options if option["id"] == code), None)

    def value(self, code):
        option = self.option(code)
        return option.get("currentValue") if option else None

    def choices(self, code):
        option = self.option(code)
        return {item["value"] for item in option.get("options", [])} if option else set()


@dataclass
class TurnResult:
    text: str
    stop_reason: str
    message_id: str | None
    usage: dict | None
    safety_stop: bool = False


@dataclass
class SteeringResult:
    state: Literal["delivered", "target_finished", "uncertain"]
    message_id: str | None = None


@dataclass(frozen=True)
class DispatchEvidence:
    state: Literal["unknown", "running", "completed", "interrupted", "failed"]
    turn_id: str | None = None
