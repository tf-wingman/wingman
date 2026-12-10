"""OpenCode ACP session identity and installed runtime settings."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from hangar.coding_agent_connector.jsonrpc import (
    JsonRpcProcess,
    ProcessClosed,
    RemoteError,
    RequestTimeout,
)
from hangar.coding_agent_connector.types import (
    Session,
    SteeringResult,
    SteeringUnsupported,
    ThreadMissing,
    TurnNotActive,
    TurnResult,
    UnsupportedSetting,
)
from hangar.coding_agent_connector.work import acp_item


@dataclass
class ActiveTurn:
    dispatch_id: str
    messages: dict[str, list[str]] = field(default_factory=dict)
    uncertain: bool = False
    on_started: Callable[[], None] | None = None
    started: bool = False

    def confirm_start(self):
        if not self.started:
            self.started = True
            if self.on_started:
                self.on_started()


class OpenCode:
    def __init__(self, rpc: JsonRpcProcess, info: dict):
        self.rpc = rpc
        self.info = info
        self.sessions: dict[str, Session] = {}
        self.turns: dict[str, ActiveTurn] = {}
        self._external_notice = rpc.on_notification
        self.on_text = None
        self.on_work = None
        self.on_request = None
        rpc.on_notification = self._observe

    async def _session_call(self, method, params, **kwargs):
        try:
            return await self.rpc.call(method, params, **kwargs)
        except RemoteError as error:
            thread_id = params["sessionId"]
            # Installed OpenCode also uses invalid-params for this exact missing-session
            # response. Other invalid parameters and transport failures establish no loss.
            confirmed_missing = (
                error.code == -32602
                and str(error) == f"Invalid params: session not found: {thread_id}"
                and isinstance(error.data, dict)
                and error.data.get("sessionId") == thread_id
            )
            if error.code == -32002 or confirmed_missing:
                raise ThreadMissing(thread_id) from error
            raise

    def _observe(self, method, params):
        if method == "session/update":
            update = params.get("update", {})
            thread_id = params.get("sessionId")
            session = self.sessions.get(thread_id)
            if session and update.get("sessionUpdate") == "config_option_update":
                session.config_options = update["configOptions"]
            turn = self.turns.get(thread_id)
            parent = not (update.get("_meta") or {}).get("opencode/child-session")
            if (
                turn
                and update.get("sessionUpdate")
                in {"agent_message_chunk", "agent_thought_chunk", "tool_call", "tool_call_update"}
                and parent
            ):
                turn.confirm_start()
            if (
                turn
                and session
                and parent
                and self.on_work
                and update.get("sessionUpdate") in ("tool_call", "tool_call_update")
            ):
                self.on_work(
                    turn.dispatch_id, update.get("toolCallId"), acp_item, update, session.workspace
                )
            if (
                turn
                and update.get("sessionUpdate") == "agent_message_chunk"
                and parent
                and update.get("content", {}).get("type") == "text"
            ):
                message_id = update.get("messageId") or "anonymous"
                text = update["content"]["text"]
                turn.messages.setdefault(message_id, []).append(text)
                if self.on_text:
                    self.on_text(turn.dispatch_id, text)
        if self._external_notice:
            self._external_notice(method, params)

    async def request(self, method, params):
        turn = self.turns.get(params.get("sessionId"))
        if not self.on_request or not turn:
            raise RemoteError(-32601, "This OpenCode request is unavailable")
        if method == "elicitation/create" and params.get("mode") == "form":
            turn.confirm_start()
            return await self.form(turn, params)
        if method != "session/request_permission":
            raise RemoteError(-32601, "This OpenCode request is unavailable")
        tool = params["toolCall"]
        choices = [
            {"id": item["optionId"], "label": item["name"]}
            for item in params["options"]
            if item["kind"] in ("allow_once", "reject_once")
        ]
        if not choices:
            return {"outcome": {"outcome": "cancelled"}}
        turn.confirm_start()
        detail = "\n".join(
            f"{location['path']}" for location in tool.get("locations", []) if location.get("path")
        )
        choice = await self.on_request(
            turn.dispatch_id, tool.get("title") or "OpenCode permission", detail[:8000], choices
        )
        return {
            "outcome": {"outcome": "selected", "optionId": choice}
            if choice
            else {"outcome": "cancelled"}
        }

    async def form(self, turn, params):
        schema = params["requestedSchema"]
        fields = schema.get("properties", {})
        required = set(schema.get("required", []))
        if not fields or len(fields) > 20:
            return {"action": "decline"}
        payload = {}
        decline, done = str(uuid4()), str(uuid4())
        for key, property_schema in fields.items():
            if key.endswith("_custom") and key.removesuffix("_custom") in fields:
                continue
            kind = property_schema.get("type", "string")
            if kind not in ("string", "array"):
                return {"action": "decline"}
            multi = kind == "array"
            choice_schema = property_schema.get("items", {}) if multi else property_schema
            choices = [
                {"id": item["const"], "label": item.get("title", item["const"])}
                for item in choice_schema.get("oneOf", choice_schema.get("anyOf", []))
                if isinstance(item.get("const"), str)
            ] or [
                {"id": item, "label": item}
                for item in choice_schema.get("enum", [])
                if isinstance(item, str)
            ]
            can_type = f"{key}_custom" in fields or not choices and not multi
            if multi and not choices:
                return {"action": "decline"}
            selected, custom = [], None
            minimum = property_schema.get("minItems", 1 if key in required else 0)
            for _ in range(len(choices) + 2 if multi else 1):
                offered = [item for item in choices if item["id"] not in selected]
                if (multi and len(selected) >= minimum) or key not in required:
                    offered.append({"id": done, "label": "Done" if selected else "Skip"})
                offered.append({"id": decline, "label": "Decline"})
                answer = await self.on_request(
                    turn.dispatch_id,
                    property_schema.get("title") or params["message"],
                    property_schema.get("description") or params["message"],
                    offered,
                    allow_text=can_type and custom is None,
                )
                if answer is None or answer == decline:
                    return {"action": "cancel" if answer is None else "decline"}
                if answer == done:
                    break
                if any(item["id"] == answer for item in choices) or not choices:
                    selected.append(answer)
                else:
                    custom = answer
                if multi and len(selected) >= property_schema.get("maxItems", len(choices)):
                    break
            if multi and selected and len(selected) < minimum:
                return {"action": "decline"}
            if selected:
                payload[key] = selected if multi else selected[0]
            if custom is not None:
                payload[f"{key}_custom"] = custom
        return {"action": "accept", "content": payload}

    async def run_turn(
        self,
        session: Session,
        prompt: list[dict],
        dispatch_id: str,
        *,
        timeout=None,
        on_started: Callable[[], None] | None = None,
    ):
        if session.thread_id in self.turns:
            raise RuntimeError("The thread already has active or uncertain work")
        turn = ActiveTurn(dispatch_id, on_started=on_started)
        self.turns[session.thread_id] = turn
        try:
            result = await self._session_call(
                "session/prompt",
                {
                    "sessionId": session.thread_id,
                    "prompt": prompt,
                },
                timeout=timeout,
            )
        except RequestTimeout, ProcessClosed, asyncio.CancelledError:
            turn.uncertain = True
            raise
        except BaseException:
            self.turns.pop(session.thread_id, None)
            raise
        self.turns.pop(session.thread_id, None)
        turn.confirm_start()
        message_id = next(reversed(turn.messages), None)
        text = "".join(turn.messages[message_id]) if message_id is not None else ""
        usage = result.get("usage")
        return TurnResult(
            text,
            result["stopReason"],
            message_id,
            usage if isinstance(usage, dict) else None,
            # OpenCode 2.4.4's ACP adapter maps provider.content-filter/content-filter
            # to refusal. Ordinary refusal text still has stopReason=end_turn.
            safety_stop=result["stopReason"] == "refusal",
        )

    def _target_turn(self, session: Session, dispatch_id: str):
        turn = self.turns.get(session.thread_id)
        if turn is None or turn.dispatch_id != dispatch_id:
            raise TurnNotActive("The control does not target the active turn")
        return turn

    async def steer(self, session: Session, prompt: list[dict], dispatch_id: str):
        self._target_turn(session, dispatch_id)
        if not ((self.info.get("_meta") or {}).get("steering") or {}).get("supported"):
            raise SteeringUnsupported("The installed OpenCode does not advertise steering")
        result = await self._session_call(
            "_session/steering",
            {
                "sessionId": session.thread_id,
                "prompt": prompt,
                "_meta": {"steering": {"idleBehavior": "promptRequired"}},
            },
        )
        if not isinstance(result, dict):
            return SteeringResult("uncertain")
        if result.get("outcome") == "injected":
            reference = result.get("messageId")
            return SteeringResult("delivered", reference if isinstance(reference, str) else None)
        if result.get("outcome") == "promptRequired" and result.get("reason") == "noRunningTurn":
            turn = self.turns.get(session.thread_id)
            if turn and turn.dispatch_id == dispatch_id and turn.uncertain:
                self.turns.pop(session.thread_id, None)
            return SteeringResult("target_finished")
        return SteeringResult("uncertain")

    async def interrupt(self, session: Session, dispatch_id: str):
        self._target_turn(session, dispatch_id)
        await self.rpc.notify("session/cancel", {"sessionId": session.thread_id})

    @classmethod
    async def start(
        cls,
        workspace: Path,
        *,
        command=None,
        on_notification=None,
        on_request=None,
        env=None,
        enable_forms=False,
    ):
        rpc = await JsonRpcProcess.start(
            command or ["opencode", "acp"],
            cwd=workspace,
            on_notification=on_notification,
            on_request=on_request,
            env=env,
        )
        try:
            info = await rpc.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {"elicitation": {"form": {}}} if enable_forms else {},
                    "clientInfo": {"name": "wingman-hangar", "version": "0.1.0"},
                },
            )
            if info.get("protocolVersion") != 1:
                raise RuntimeError("OpenCode did not negotiate ACP version 1")
            return cls(rpc, info)
        except BaseException:
            await rpc.close()
            raise

    async def create_thread(self, workspace: Path) -> Session:
        workspace = workspace.resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError("The agent workspace must be a directory")
        result = await self.rpc.call("session/new", {"cwd": str(workspace), "mcpServers": []})
        session = Session(result["sessionId"], workspace, result.get("configOptions", []))
        self.sessions[session.thread_id] = session
        return session

    async def resume_thread(self, thread_id: str, workspace: Path) -> Session:
        workspace = workspace.resolve(strict=True)
        supported = self.info.get("agentCapabilities", {}).get("sessionCapabilities", {})
        method = "session/resume" if "resume" in supported else "session/load"
        result = await self._session_call(
            method, {"sessionId": thread_id, "cwd": str(workspace), "mcpServers": []}
        )
        session = Session(thread_id, workspace, result.get("configOptions", []))
        self.sessions[thread_id] = session
        return session

    async def _set(self, session: Session, code: str, value: str):
        if value not in session.choices(code):
            raise UnsupportedSetting(code, f"The installed connector does not offer {code}={value}")
        response = await self._session_call(
            "session/set_config_option",
            {"sessionId": session.thread_id, "configId": code, "value": value},
        )
        session.config_options = response["configOptions"]

    async def settings(self, session: Session, *, model: str | None, effort: str | None):
        previous_model, previous_effort = session.value("model"), session.value("effort")
        try:
            if model is not None:
                await self._set(session, "model", model)
            if effort is not None and (effort != "default" or session.choices("effort")):
                await self._set(session, "effort", effort)
        except UnsupportedSetting:
            if session.value("model") != previous_model and previous_model is not None:
                await self._set(session, "model", previous_model)
                if previous_effort is not None:
                    await self._set(session, "effort", previous_effort)
            raise
        return {"model": session.value("model"), "effort": session.value("effort") or "default"}

    async def detach(self, session: Session):
        await self._session_call("session/close", {"sessionId": session.thread_id})
        self.sessions.pop(session.thread_id, None)

    async def close(self):
        await self.rpc.close()
