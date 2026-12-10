"""Coding clients admit work on the owner and read its durable receipt."""

import asyncio
from datetime import datetime
from hashlib import sha256
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator
from wingman_wire.errors import ApiError
from wingman_wire.models import Attachment, WireModel

from hangar.agent_harness.control import Control, ControlInput, ControlReceipt, apply
from hangar.agent_harness.decisions import Answer, Decision
from hangar.agent_harness.turn import CommanderText, accept_commander_text, read
from hangar.agent_registry.gateway import NodeGateway
from hangar.agent_registry.instances import InstanceDirectory
from hangar.coding_agent_connector.work import WorkReport, WorkSummary


class CodingInput(WireModel):
    text: str = Field(max_length=150_000)
    attachments: list[Attachment] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def content(self):
        if not self.text.strip() and not self.attachments:
            raise ValueError("Supply message text or an attachment")
        return self


class ProjectLaunch(WireModel):
    project_id: UUID
    name: str
    request_id: UUID | None
    delegation_state: str | None
    delegation_error: str | None


class TurnReceipt(WireModel):
    request_id: UUID
    instance_id: UUID
    conversation_id: UUID
    input_entry_id: UUID
    output_entry_id: UUID | None
    state: str
    error_code: str | None
    stop_reason: str | None
    created_at: datetime
    project_launch: ProjectLaunch | None = None

    @classmethod
    def from_turn(cls, turn):
        return cls(**{field: turn[field] for field in cls.model_fields})


class CodingState(WireModel):
    actions: list[Literal["send", "steer", "interrupt", "answer"]]
    turn: TurnReceipt | None
    task_id: UUID | None
    requests: list[Decision]


class CodingActivity(CodingState):
    text: str
    work: WorkSummary | None = None


async def owner(connection, instance_id, cluster_id):
    row = await (
        await connection.execute(
            "SELECT node_id FROM hangar.agent_instance WHERE id=%s AND cluster_id=%s",
            (instance_id, cluster_id),
        )
    ).fetchone()
    if not row:
        raise ApiError(404, "unknown_instance", "Instance does not belong to this cluster")
    return row["node_id"]


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("coding_turns")
    directory = InstanceDirectory(app.state.settings)

    @router.get("/instances/{instance_id}/coding", response_model=CodingState)
    async def state(instance_id: UUID):
        settings = app.state.settings
        async with app.state.database.transaction() as connection:
            instance = await directory.read(connection, instance_id)
            row = await (
                await connection.execute(
                    "SELECT a.node_id,n.spawning_fenced,n.deleted_at,"
                    "(SELECT task_id FROM formation.worker_assignment w "
                    "WHERE w.agent_id=a.id LIMIT 1) AS task_id,"
                    "(SELECT t.request_id FROM hangar.thread_turn t "
                    "JOIN hangar.conversation_entry i ON i.id=t.input_entry_id "
                    "WHERE t.instance_id=a.id "
                    "AND (i.commander_text IS NOT NULL OR t.state_id IN (1,2,4)) "
                    "ORDER BY (t.state_id IN (1,2,4)) DESC,t.created_at DESC,t.id DESC "
                    "LIMIT 1) AS request_id,"
                    "EXISTS (SELECT 1 FROM hangar.thread_turn t WHERE t.instance_id=a.id "
                    "AND t.state_id IN (1,2,4)) AS pending,"
                    "EXISTS (SELECT 1 FROM hangar.inbound_message m JOIN hangar.inbound_delivery d "
                    "ON d.message_id=m.id WHERE m.instance_id=a.id AND d.state_id<>3) "
                    "AS chat_pending,(SELECT o.capabilities->'steering' = 'true'::jsonb "
                    "FROM hangar.connector_observation o "
                    "JOIN hangar.coding_tool c ON c.id=o.connector_id "
                    "WHERE o.node_id=a.node_id AND c.code=%s "
                    "ORDER BY o.observed_at DESC,o.id DESC LIMIT 1) AS steering "
                    "FROM hangar.agent_instance a "
                    "JOIN hangar.node n ON n.id=a.node_id WHERE a.id=%s",
                    (instance["connector"], instance_id),
                )
            ).fetchone()
            turn = (
                await read(connection, row["request_id"], row["node_id"])
                if row["request_id"]
                else None
            )
            requests = (
                await (
                    await connection.execute(
                        "SELECT * FROM hangar.coding_request WHERE turn_id=%s "
                        "ORDER BY (closed_at IS NULL) DESC,created_at DESC,id DESC LIMIT 50",
                        (turn["id"],),
                    )
                ).fetchall()
                if turn
                else []
            )
        can_send = (
            instance["base_group"] in ("direct", "wingman", "coordinator")
            and instance["status"] == "idle"
            and instance["thread_ref"]
            and (row["node_id"] == settings.node_id or instance["reachability"] == "reachable")
            and not (
                row["spawning_fenced"] or row["deleted_at"] or row["pending"] or row["chat_pending"]
            )
        )
        actions = ["send"] if can_send else []
        if (
            turn
            and turn["state"] in ("pending", "running")
            and any(request["closed_at"] is None for request in requests)
            and (row["node_id"] == settings.node_id or instance["reachability"] == "reachable")
        ):
            actions.append("answer")
        if (
            turn
            and turn["state"] == "running"
            and turn["commander_text"] is not None
            and turn["dispatch_id"] is None
            and not row["spawning_fenced"]
            and not row["deleted_at"]
            and (row["node_id"] == settings.node_id or instance["reachability"] == "reachable")
        ):
            actions.append("interrupt")
            # The verified Codex interface supports turn-targeted steering.
            if instance["connector"] == "codex" or row["steering"]:
                actions.append("steer")
        return CodingState(
            actions=actions,
            turn=TurnReceipt.from_turn(turn) if turn else None,
            task_id=row["task_id"],
            requests=[Decision.from_row(request, turn["request_id"]) for request in requests],
        )

    @router.get("/instances/{instance_id}/events")
    async def events(instance_id: UUID):
        database, settings = app.state.database, app.state.settings
        async with database.transaction() as connection:
            node_id = await owner(connection, instance_id, settings.cluster_id)

        async def stream():
            if node_id != settings.node_id:
                try:
                    async with NodeGateway(database, settings).peer(node_id) as peer:
                        async with peer.http.stream(
                            "GET", f"instances/{instance_id}/events"
                        ) as reply:
                            reply.raise_for_status()
                            async for chunk in reply.aiter_bytes():
                                yield chunk
                except ApiError as error:
                    yield f"event: unavailable\ndata: {error.body.model_dump_json()}\n\n"
                return
            last = None
            last_sent = monotonic()
            while True:
                current = await state(instance_id)
                turn = current.turn
                text = (
                    app.state.harness.live_text.get(str(turn.request_id), "")
                    if turn and turn.state in ("pending", "running")
                    else ""
                )
                capture = (
                    app.state.harness.live_work.get(str(turn.request_id))
                    if turn and turn.state in ("pending", "running")
                    else None
                )
                work = capture.report() if capture else None
                body = CodingActivity(
                    **current.model_dump(), text=text, work=work.summary() if work else None
                ).model_dump_json()
                now = monotonic()
                if body != last:
                    cursor = sha256(body.encode()).hexdigest()
                    yield f"event: snapshot\nid: {cursor}\ndata: {body}\n\n"
                    last, last_sent = body, now
                elif now - last_sent >= 10:
                    yield ": keepalive\n\n"
                    last_sent = now
                await asyncio.sleep(0.5)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/instances/{instance_id}/turns", response_model=TurnReceipt, status_code=202)
    async def send(
        instance_id: UUID, body: CodingInput, idempotency_key: Annotated[UUID, Header()]
    ):
        database, settings = app.state.database, app.state.settings
        async with database.transaction() as connection:
            node_id = await owner(connection, instance_id, settings.cluster_id)
        if node_id != settings.node_id:
            status, result = await NodeGateway(database, settings).call(
                node_id,
                "POST",
                f"instances/{instance_id}/turns",
                body=body.model_dump(mode="json"),
                key=str(idempotency_key),
            )
            if status >= 400:
                raise ApiError(status, **result)
            receipt = TurnReceipt.model_validate(result)
            if receipt.instance_id != instance_id or receipt.request_id != idempotency_key:
                raise ApiError(503, "node_api_mismatch", "The owner returned another turn")
            return receipt
        harness = app.state.harness
        turn = await accept_commander_text(
            database,
            settings,
            CommanderText(
                request_id=idempotency_key,
                instance_id=instance_id,
                text=body.text,
                attachments=body.attachments,
                coding_client=True,
            ),
            attachment_directory=getattr(harness.files, "directory", None),
        )
        harness.start(idempotency_key)
        return TurnReceipt.from_turn(turn)

    @router.get("/instances/{instance_id}/turns/{request_id}", response_model=TurnReceipt)
    async def receipt(instance_id: UUID, request_id: UUID):
        async with app.state.database.transaction() as connection:
            node_id = await owner(connection, instance_id, app.state.settings.cluster_id)
            turn = await read(connection, request_id, node_id)
        if turn["instance_id"] != instance_id or turn["commander_text"] is None:
            raise ApiError(404, "unknown_turn", "No Coding turn belongs to this instance and key")
        return TurnReceipt.from_turn(turn)

    @router.get(
        "/instances/{instance_id}/turns/{request_id}/work", response_model=WorkReport | None
    )
    async def turn_work(instance_id: UUID, request_id: UUID):
        database, settings = app.state.database, app.state.settings
        async with database.transaction() as connection:
            node_id = await owner(connection, instance_id, settings.cluster_id)
            row = await (
                await connection.execute(
                    "SELECT work->'report' AS report,state_id FROM hangar.thread_turn "
                    "WHERE instance_id=%s AND request_id=%s",
                    (instance_id, request_id),
                )
            ).fetchone()
        if row is None:
            raise ApiError(404, "unknown_turn", "No turn belongs to this instance and key")
        if row["report"] is not None or row["state_id"] not in (1, 2):
            return row["report"]
        if node_id == settings.node_id:
            capture = app.state.harness.live_work.get(str(request_id))
            return capture.report() if capture else None
        status, result = await NodeGateway(database, settings).call(
            node_id, "GET", f"instances/{instance_id}/turns/{request_id}/work"
        )
        if status >= 400:
            raise ApiError(status, **result)
        return result

    @router.post(
        "/instances/{instance_id}/turns/{request_id}/{action}",
        response_model=ControlReceipt,
        status_code=202,
    )
    async def control(
        instance_id: UUID,
        request_id: UUID,
        action: Control,
        body: ControlInput,
        idempotency_key: Annotated[UUID, Header()],
    ):
        database, settings = app.state.database, app.state.settings
        async with database.transaction() as connection:
            node_id = await owner(connection, instance_id, settings.cluster_id)
        if node_id == settings.node_id:
            return await apply(
                app.state.harness, instance_id, request_id, action, body, idempotency_key
            )
        status, result = await NodeGateway(database, settings).call(
            node_id,
            "POST",
            f"instances/{instance_id}/turns/{request_id}/{action}",
            body=body.model_dump(mode="json"),
            key=str(idempotency_key),
        )
        if status >= 400:
            raise ApiError(status, **result)
        receipt = ControlReceipt.model_validate(result)
        if (
            receipt.instance_id != instance_id
            or receipt.request_id != request_id
            or receipt.action != action
        ):
            raise ApiError(503, "node_api_mismatch", "The owner returned another control")
        return receipt

    @router.post(
        "/instances/{instance_id}/turns/{request_id}/requests/{decision_id}/answer",
        response_model=Decision,
    )
    async def answer(
        instance_id: UUID,
        request_id: UUID,
        decision_id: UUID,
        body: Answer,
        idempotency_key: Annotated[UUID, Header()],
    ):
        database, settings = app.state.database, app.state.settings
        async with database.transaction() as connection:
            node_id = await owner(connection, instance_id, settings.cluster_id)
        if node_id == settings.node_id:
            return await app.state.harness.decisions.answer(
                instance_id, request_id, decision_id, body.choice, idempotency_key
            )
        status, result = await NodeGateway(database, settings).call(
            node_id,
            "POST",
            f"instances/{instance_id}/turns/{request_id}/requests/{decision_id}/answer",
            body=body.model_dump(mode="json"),
            key=str(idempotency_key),
        )
        if status >= 400:
            raise ApiError(status, **result)
        decision = Decision.model_validate(result)
        if decision.id != decision_id or decision.request_id != request_id:
            raise ApiError(503, "node_api_mismatch", "The owner returned another request")
        return decision

    app.include_router(router)
