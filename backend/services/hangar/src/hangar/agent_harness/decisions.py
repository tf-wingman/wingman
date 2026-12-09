"""Record and resolve one provider request against its owning native turn."""

import asyncio
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import Field
from wingman_wire.errors import ApiError
from wingman_wire.models import WireModel

from hangar.agent_harness.turn import read
from hangar.coding_agent_connector.jsonrpc import RemoteError
from hangar.conversation.record import EntryDraft, append


class Choice(WireModel):
    id: str
    label: str


class Prompt(WireModel):
    title: str
    detail: str
    choices: list[Choice]
    allow_text: bool = False


class Decision(WireModel):
    id: UUID
    request_id: UUID
    question_entry_id: UUID
    prompt: Prompt
    choice: str | None
    answer_entry_id: UUID | None
    closed: bool

    @classmethod
    def from_row(cls, row, turn_request):
        return cls(
            id=row["id"],
            request_id=turn_request,
            question_entry_id=row["question_entry_id"],
            prompt=row["prompt"],
            choice=row["choice"],
            answer_entry_id=row["answer_entry_id"],
            closed=row["closed_at"] is not None,
        )


class Answer(WireModel):
    choice: str = Field(min_length=1, max_length=2000)


class Decisions:
    def __init__(self, database, settings):
        self.database, self.settings = database, settings
        self.waiters = {}

    async def ask(self, request_id, title, detail, choices, *, allow_text=False):
        key = UUID(request_id)
        waiter = asyncio.get_running_loop().create_future()
        request = Prompt(title=title, detail=detail, choices=choices, allow_text=allow_text)
        decision_id = None
        try:
            async with self.database.transaction() as connection:
                turn = await read(connection, key, self.settings.node_id)
                if turn["state"] not in ("pending", "running") or (
                    turn["commander_text"] is None and turn["dispatch_id"] is None
                ):
                    raise RemoteError(-32601, "This turn does not accept interactive decisions")
                question = await append(
                    connection,
                    turn["conversation_id"],
                    EntryDraft(
                        kind="question",
                        actor={"kind": "agent", "id": turn["instance_id"]},
                        text=f"{title}\n{detail}".rstrip(),
                        attachments=[],
                        task_id=turn["task_id"],
                    ),
                )
                row = await (
                    await connection.execute(
                        "INSERT INTO hangar.coding_request (turn_id,question_entry_id,prompt) "
                        "VALUES (%s,%s,%s) RETURNING id",
                        (turn["id"], question["id"], Jsonb(request.model_dump(mode="json"))),
                    )
                ).fetchone()
                decision_id = row["id"]
                self.waiters[decision_id] = (key, waiter)
            return await waiter
        finally:
            if decision_id is not None:
                self.waiters.pop(decision_id, None)
                async with self.database.transaction() as connection:
                    await connection.execute(
                        "UPDATE hangar.coding_request SET closed_at=now() "
                        "WHERE id=%s AND closed_at IS NULL",
                        (decision_id,),
                    )

    async def answer(self, instance_id, request_id, decision_id, choice, key):
        try:
            async with self.database.transaction() as connection:
                turn = await read(connection, request_id, self.settings.node_id)
                row = await (
                    await connection.execute(
                        "SELECT * FROM hangar.coding_request WHERE id=%s AND turn_id=%s FOR UPDATE",
                        (decision_id, turn["id"]),
                    )
                ).fetchone()
                if row is None or turn["instance_id"] != instance_id:
                    raise ApiError(
                        404, "unknown_coding_request", "This turn has no matching request"
                    )
                if row["answer_key"] == key and row["choice"] == choice:
                    return Decision.from_row(row, request_id)
                target = self.waiters.get(decision_id)
                if row["closed_at"] is not None or not target or target[1].done():
                    raise ApiError(
                        409, "coding_request_closed", "The request has already been closed"
                    )
                decision = Decision.from_row(row, request_id)
                selected = next(
                    (item for item in decision.prompt.choices if item.id == choice), None
                )
                if not selected and (not decision.prompt.allow_text or not choice.strip()):
                    raise ApiError(
                        422, "invalid_choice", "Choose an option offered for this request"
                    )
                answer = await append(
                    connection,
                    turn["conversation_id"],
                    EntryDraft(
                        kind="answer",
                        actor={"kind": "commander"},
                        text=selected.label if selected else choice,
                        attachments=[],
                        task_id=turn["task_id"],
                    ),
                )
                row = await (
                    await connection.execute(
                        "UPDATE hangar.coding_request SET choice=%s,answer_key=%s, "
                        "answer_entry_id=%s, "
                        "closed_at=now() WHERE id=%s RETURNING *",
                        (choice, key, answer["id"], decision_id),
                    )
                ).fetchone()
        except UniqueViolation as error:
            raise ApiError(
                409, "idempotency_conflict", "Key was used for another decision"
            ) from error
        if not target[1].done():
            target[1].set_result(choice)
        return Decision.from_row(row, request_id)

    def expire(self, request_id):
        for turn_id, waiter in self.waiters.values():
            if turn_id == request_id and not waiter.done():
                waiter.set_result(None)
