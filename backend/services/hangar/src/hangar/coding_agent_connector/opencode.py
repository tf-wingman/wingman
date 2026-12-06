"""OpenCode ACP session identity and installed runtime settings."""

from dataclasses import dataclass
from pathlib import Path

from hangar.coding_agent_connector.jsonrpc import JsonRpcProcess, RemoteError


class UnsupportedSetting(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


class ThreadMissing(RuntimeError):
    """The provider explicitly confirmed absence of a saved thread."""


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


class OpenCode:
    def __init__(self, rpc: JsonRpcProcess, info: dict):
        self.rpc = rpc
        self.info = info
        self.sessions: dict[str, Session] = {}

    @classmethod
    async def start(cls, workspace: Path, *, command=None, on_notification=None, on_request=None):
        rpc = await JsonRpcProcess.start(
            command or ["opencode", "acp"],
            cwd=workspace,
            on_notification=on_notification,
            on_request=on_request,
        )
        try:
            info = await rpc.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {},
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
        try:
            result = await self.rpc.call(
                method, {"sessionId": thread_id, "cwd": str(workspace), "mcpServers": []}
            )
        except RemoteError as error:
            # OpenCode 2.4.4 reports a missing session as invalid params, with
            # the exact session identity in both message and structured data.
            # Other invalid parameters, process failures and timeouts do not
            # establish that the saved thread was lost.
            confirmed_missing = (
                error.code == -32602
                and str(error) == f"Invalid params: session not found: {thread_id}"
                and isinstance(error.data, dict)
                and error.data.get("sessionId") == thread_id
            )
            if error.code == -32002 or confirmed_missing:
                raise ThreadMissing(thread_id) from error
            raise
        session = Session(thread_id, workspace, result.get("configOptions", []))
        self.sessions[thread_id] = session
        return session

    async def _set(self, session: Session, code: str, value: str):
        if value not in session.choices(code):
            raise UnsupportedSetting(code, f"The installed connector does not offer {code}={value}")
        response = await self.rpc.call(
            "session/set_config_option",
            {"sessionId": session.thread_id, "configId": code, "value": value},
        )
        session.config_options = response["configOptions"]

    async def settings(self, session: Session, *, model: str | None, effort: str | None):
        previous_model, previous_effort = session.value("model"), session.value("effort")
        try:
            if model is not None:
                await self._set(session, "model", model)
            if effort is not None:
                await self._set(session, "effort", effort)
        except UnsupportedSetting:
            if session.value("model") != previous_model and previous_model is not None:
                await self._set(session, "model", previous_model)
                if previous_effort is not None:
                    await self._set(session, "effort", previous_effort)
            raise
        return {"model": session.value("model"), "effort": session.value("effort")}

    async def detach(self, session: Session):
        await self.rpc.call("session/close", {"sessionId": session.thread_id})
        self.sessions.pop(session.thread_id, None)

    async def close(self):
        await self.rpc.close()
