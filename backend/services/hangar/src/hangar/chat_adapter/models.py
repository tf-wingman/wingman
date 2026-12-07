"""Read-only chat delivery evidence, distinct from the prepared Conversation transcript."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from wingman_wire.models import Actor, Attachment, Hash, WireModel

from hangar.chat_adapter.inbox import Platform


class ChatQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None
    node_id: UUID | None = None
    instance_id: UUID | None = None
    account_id: UUID | None = None
    platform: Platform | None = None


class InboxQuery(ChatQuery):
    state: Literal["pending", "ready", "accepted", "stalled"] | None = None


class ReceivedFile(WireModel):
    position: int
    filename: str
    hash: Hash | None


class InboundView(WireModel):
    id: UUID
    node_id: UUID
    instance_id: UUID
    conversation_id: UUID
    account_id: UUID
    platform: Platform
    external_account_id: str
    platform_message_id: str
    dm_id: str
    is_dm: bool
    topic_id: int | None
    sender_handle: str
    text: str
    attachments: list[ReceivedFile]
    arrival_sequence: int
    received_at: datetime
    state: Literal["pending", "ready", "accepted", "stalled"]
    prepared_entry_id: UUID | None
    blocked_by_message_id: UUID | None
    error_code: str | None
    attempt_count: int
    last_attempt_at: datetime | None
    retry_at: datetime | None
    updated_at: datetime


SendState = Literal["pending", "sending", "delivered", "uncertain", "rejected"]


class OutboxQuery(ChatQuery):
    state: SendState | None = None


class SentPart(WireModel):
    id: UUID
    position: int
    kind: Literal["text", "file"]
    text: str | None
    hash: Hash | None
    filename: str | None
    state: SendState
    attempt_count: int
    first_attempt_at: datetime | None
    last_attempt_at: datetime | None
    retry_at: datetime | None
    external_message_id: str | None
    error_code: str | None
    delivered_at: datetime | None


class OutboundView(WireModel):
    id: UUID
    node_id: UUID
    instance_id: UUID
    conversation_id: UUID
    conversation_entry_id: UUID
    source_message_id: UUID | None
    text: str
    attachments: list[ReceivedFile]
    state: SendState
    account_id: UUID | None
    platform: Platform | None
    external_account_id: str | None
    dm_id: str | None
    is_dm: bool | None
    topic_id: int | None
    selected_at: datetime | None
    delivered_at: datetime | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    parts: list[SentPart]


class AccountView(WireModel):
    id: UUID
    node_id: UUID
    instance_id: UUID
    platform: Platform
    external_account_id: str
    state: Literal["connecting", "online", "offline", "error", "never_seen"]
    error_code: str | None
    observed_at: datetime | None


class PublishMessage(WireModel):
    actor: Actor
    instance_id: UUID
    source_message_id: UUID | None = None
    kind: Literal["result", "question"] = "result"
    text: str
    attachments: list[Attachment] = Field(default_factory=list)

    @model_validator(mode="after")
    def agent_output(self):
        if self.actor.kind != "agent" or self.actor.id != self.instance_id:
            raise ValueError("Attribute the output to its sending agent instance")
        if not self.text and not self.attachments:
            raise ValueError("Supply output text or an attachment")
        return self
