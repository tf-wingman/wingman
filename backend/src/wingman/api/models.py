"""HTTP request and gossip message schemas."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


ID = r'^[a-zA-Z0-9_-]{1,80}$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class ChatInput(Model):
    request_id: str = Field(pattern=ID)
    conversation_id: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=50000)
    agent: str | None = None
    runtime: str | None = None


class WorkerInput(Model):
    agent: str | None = None
    title: str = Field(min_length=1, max_length=200)
    directory: str | None = None
    runtime: str | None = None


class ChatEvent(Model):
    agent: str | None = None
    id: str = Field(min_length=1, max_length=200)
    request_id: str = Field(pattern=ID)
    conversation_id: str = Field(pattern=ID)
    text: str = Field(max_length=100000)
    role: Literal['user', 'assistant']
    actor: str = Field(min_length=1, max_length=400)
    at: float = Field(ge=0)
    reply_to: str | None = None
    error: bool = False
    runtime: str | None = None


class ForwardChat(Model):
    network_id: str
    event: ChatEvent
    history: list[ChatEvent] = Field(default_factory=list, max_length=2000)


class Events(Model):
    network_id: str
    events: list[ChatEvent] = Field(max_length=200)


class EventQuery(Model):
    network_id: str
    ids: list[str] = Field(max_length=200)


class Execution(Model):
    task_id: str = Field(pattern=ID)
    agent_name: str = Field(pattern=r'^[a-zA-Z][a-zA-Z0-9_-]{0,63}$')
    mode: Literal['run', 'review'] = 'run'
    leader_id: str
    view: str
    term: int = Field(ge=1)
    runtime: str | None = None


class Dispatch(Model):
    task_id: str = Field(pattern=ID)
    node_id: str
    agent_name: str = Field(pattern=r'^[a-zA-Z][a-zA-Z0-9_-]{0,63}$')
    mode: Literal['run', 'review'] = 'run'
    actor: str | None = None
    forwarded: bool = False
    runtime: str | None = None


class Settings(Model):
    capacity: int = Field(ge=1, le=64)


class SelectionInput(Model):
    runtime: str | None = None
    capabilities: list[str] | None = None
    memories: list[str] | None = None
