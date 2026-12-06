"""Provider-independent turn results and control evidence."""

from dataclasses import dataclass
from typing import Literal


class ThreadMissing(RuntimeError):
    """The provider explicitly confirmed absence of a saved thread."""


class TurnNotActive(ValueError):
    """No control request was sent because the target is not locally active."""


class SteeringUnsupported(RuntimeError):
    """No control request was sent because the provider lacks steering."""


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
