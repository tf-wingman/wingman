"""Read-only chat delivery evidence, distinct from the prepared Conversation transcript."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.models import Hash, WireModel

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
