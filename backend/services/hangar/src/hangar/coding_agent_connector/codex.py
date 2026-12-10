"""Codex app-server threads implement the same hosting and turn contract as ACP."""

import asyncio
from pathlib import Path

from hangar.coding_agent_connector.codex_turn import ActiveTurn
from hangar.coding_agent_connector.jsonrpc import (
    JsonRpcProcess,
    ProcessClosed,
    RemoteError,
    RequestTimeout,
)
from hangar.coding_agent_connector.types import (
    DispatchEvidence,
    Session,
    SteeringResult,
    ThreadMissing,
    TurnNotActive,
    UnsupportedSetting,
)
from hangar.coding_agent_connector.work import codex_item


class Codex:
    def __init__(self, rpc, models, hello):
        self.rpc, self.models = rpc, {item["model"]: item for item in models}
        self.sessions, self.turns = {}, {}
        self.info = {
            "agentInfo": {"name": "Codex app-server", "version": hello.get("userAgent")},
            "agentCapabilities": {"sessionCapabilities": {"resume": {}}},
            "_meta": {"steering": {"supported": True}},
        }
        self.external_notice = rpc.on_notification
        self.on_text = None
        self.on_work = None
        self.on_request = None
        rpc.on_notification = self.observe

    def observe(self, method, params):
        turn = self.turns.get(params.get("threadId"))
        if turn:
            turn.observe(method, params)
            session = self.sessions.get(params.get("threadId"))
            if self.on_work and session and turn.turn_id:
                items = []
                if method in ("item/started", "item/completed") and turn.turn_id == params.get(
                    "turnId"
                ):
                    items = (params["item"],)
                elif method == "turn/completed" and turn.turn_id == params["turn"].get("id"):
                    items = params["turn"].get("items", [])
                for item in items:
                    self.on_work(
                        turn.dispatch_id, item.get("id"), codex_item, item, session.workspace
                    )
            if (
                self.on_text
                and method == "item/agentMessage/delta"
                and turn.turn_id == params.get("turnId")
                and isinstance(params.get("delta"), str)
            ):
                self.on_text(turn.dispatch_id, params["delta"])
        if self.external_notice:
            self.external_notice(method, params)

    async def request(self, method, params):
        titles = {
            "item/commandExecution/requestApproval": "Command approval",
            "item/fileChange/requestApproval": "File change approval",
        }
        turn = self.turns.get(params.get("threadId"))
        if not self.on_request or not turn or turn.turn_id != params.get("turnId"):
            raise RemoteError(-32601, "This Codex request is unavailable")
        if method == "item/tool/requestUserInput":
            questions = params["questions"]
            if any(question.get("isSecret") for question in questions):
                raise RemoteError(-32601, "Use the provider credential flow for secret input")
            answers = {}
            for question in questions:
                choices = [
                    {"id": option["label"], "label": option["label"]}
                    for option in question.get("options") or []
                ]
                answer = await self.on_request(
                    turn.dispatch_id,
                    question["header"],
                    question["question"],
                    choices,
                    allow_text=question["isOther"] or not choices,
                )
                if answer is None:
                    break
                answers[question["id"]] = {"answers": [answer]}
            return {"answers": answers}
        if method not in titles:
            raise RemoteError(-32601, "This Codex request is unavailable")
        detail = "\n".join(
            f"{label} {params[field]}"
            for label, field in (
                ("Command", "command"),
                ("Directory", "cwd"),
                ("Write access", "grantRoot"),
                ("Reason", "reason"),
            )
            if isinstance(params.get(field), str) and params[field]
        )
        choice = await self.on_request(
            turn.dispatch_id,
            titles[method],
            detail[:8000],
            [{"id": "accept", "label": "Allow once"}, {"id": "decline", "label": "Decline"}],
        )
        return {"decision": choice or "decline"}

    @property
    def supported_settings(self):
        return [
            {
                "model": code,
                "efforts": sorted(
                    item["reasoningEffort"] for item in model["supportedReasoningEfforts"]
                ),
            }
            for code, model in sorted(self.models.items())
        ]

    @classmethod
    async def start(
        cls, workspace, *, command=None, env=None, on_notification=None, on_request=None
    ):
        rpc = await JsonRpcProcess.start(
            command or ["codex", "app-server", "--stdio"],
            cwd=workspace,
            env=env,
            protocol="codex",
            on_notification=on_notification,
            on_request=on_request,
        )
        try:
            hello = await rpc.call(
                "initialize", {"clientInfo": {"name": "wingman-hangar", "version": "0.1.0"}}
            )
            await rpc.notify("initialized", {})
            models, cursor = [], None
            while True:
                page = await rpc.call("model/list", {"limit": 100, "cursor": cursor})
                models.extend(page["data"])
                cursor = page.get("nextCursor")
                if not cursor:
                    return cls(rpc, models, hello)
        except BaseException:
            await rpc.close()
            raise

    async def session_call(self, method, params):
        try:
            return await self.rpc.call(method, params)
        except RemoteError as error:
            thread_id = params.get("threadId")
            if (
                thread_id
                and error.code == -32600
                and str(error) == f"no rollout found for thread id {thread_id}"
            ):
                raise ThreadMissing(thread_id) from error
            raise

    def session(self, response, workspace):
        thread = response["thread"]
        if Path(response["cwd"]).resolve(strict=True) != workspace:
            raise ValueError("The saved provider thread belongs to another workspace")
        model = response["model"]
        offered = self.models.get(model, {})
        session = Session(
            thread["id"],
            workspace,
            [
                {
                    "id": "model",
                    "currentValue": model,
                    "options": [{"value": code} for code in self.models],
                },
                {
                    "id": "effort",
                    "currentValue": response.get("reasoningEffort"),
                    "options": [
                        {"value": effort["reasoningEffort"]}
                        for effort in offered.get("supportedReasoningEfforts", [])
                    ],
                },
            ],
        )
        self.sessions[session.thread_id] = session
        return session

    async def create_thread(self, workspace):
        workspace = workspace.resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError("The agent workspace must be a directory")
        response = await self.rpc.call("thread/start", {"cwd": str(workspace), "ephemeral": False})
        # Naming materializes the otherwise empty rollout without injecting a user turn.
        await self.rpc.call(
            "thread/name/set", {"threadId": response["thread"]["id"], "name": "Wingman agent"}
        )
        return self.session(response, workspace)

    async def resume_thread(self, thread_id, workspace):
        response = await self.session_call("thread/resume", {"threadId": thread_id})
        if response["thread"]["id"] != thread_id:
            raise ValueError("Codex resumed another thread")
        return self.session(response, workspace.resolve(strict=True))

    async def settings(self, session, *, model, effort):
        model, effort = model or session.value("model"), effort or session.value("effort")
        if model not in self.models:
            raise UnsupportedSetting("model", "The installed Codex does not offer this model")
        offered = {
            item["reasoningEffort"] for item in self.models[model]["supportedReasoningEfforts"]
        }
        if effort not in offered:
            raise UnsupportedSetting("effort", "The installed Codex does not offer this effort")
        try:
            response = await self.session_call(
                "thread/read", {"threadId": session.thread_id, "includeTurns": False}
            )
        except RemoteError as error:
            if error.code != -32600 or str(error) != f"thread not loaded: {session.thread_id}":
                raise
            response = await self.session_call("thread/resume", {"threadId": session.thread_id})
        thread = response["thread"]
        if thread["id"] != session.thread_id:
            raise ValueError("Codex changed thread identity")
        # Loaded Codex threads ignore resume-time overrides. The app-server's supported
        # setting operation is a model/effort override on the next turn/start. Validate
        # it against its catalog now; Hangar pins these same values on every native turn.
        updated = self.session(
            {"thread": thread, "cwd": thread["cwd"], "model": model, "reasoningEffort": effort},
            session.workspace,
        )
        session.config_options = updated.config_options
        effective = {"model": session.value("model"), "effort": session.value("effort")}
        return effective

    async def run_turn(self, session, prompt, dispatch_id, *, timeout=None, on_started=None):
        if session.thread_id in self.turns:
            raise RuntimeError("The thread already has active or uncertain work")
        turn = ActiveTurn(dispatch_id, asyncio.get_running_loop().create_future(), on_started)
        self.turns[session.thread_id] = turn
        closed = asyncio.create_task(self.rpc.wait_closed())
        try:
            async with asyncio.timeout(timeout):
                response = await self.rpc.call(
                    "turn/start",
                    {
                        "threadId": session.thread_id,
                        "input": prompt,
                        "clientUserMessageId": dispatch_id,
                        "model": session.value("model"),
                        "effort": session.value("effort"),
                    },
                    timeout=timeout,
                )
                turn.start(response["turn"]["id"])
                await asyncio.wait({turn.completed, closed}, return_when=asyncio.FIRST_COMPLETED)
                if not turn.completed.done():
                    raise ProcessClosed("Codex disconnected before its turn outcome")
                result = turn.result(turn.completed.result())
        except (TimeoutError, ProcessClosed, asyncio.CancelledError) as error:
            turn.uncertain = True
            if isinstance(error, TimeoutError):
                raise RequestTimeout("Codex turn outcome was not confirmed") from error
            raise
        except BaseException:
            self.turns.pop(session.thread_id, None)
            raise
        else:
            self.turns.pop(session.thread_id, None)
            return result
        finally:
            closed.cancel()
            await asyncio.gather(closed, return_exceptions=True)

    def target(self, session, dispatch_id):
        turn = self.turns.get(session.thread_id)
        if not turn or turn.dispatch_id != dispatch_id or not turn.turn_id:
            raise TurnNotActive("The control does not target a confirmed active turn")
        return turn

    async def steer(self, session, prompt, dispatch_id):
        turn = self.target(session, dispatch_id)
        if turn.completed.done():
            return SteeringResult("target_finished")
        response = await self.session_call(
            "turn/steer",
            {
                "threadId": session.thread_id,
                "expectedTurnId": turn.turn_id,
                "input": prompt,
            },
        )
        return SteeringResult(
            "delivered" if response.get("turnId") == turn.turn_id else "uncertain"
        )

    async def interrupt(self, session, dispatch_id):
        turn = self.target(session, dispatch_id)
        await self.session_call(
            "turn/interrupt", {"threadId": session.thread_id, "turnId": turn.turn_id}
        )

    async def detach(self, session):
        await self.session_call("thread/unsubscribe", {"threadId": session.thread_id})
        self.sessions.pop(session.thread_id, None)

    async def observe_dispatch(self, thread_id, dispatch_id):
        matches, cursor = {}, None
        while True:
            page = await self.session_call(
                "thread/turns/list",
                {
                    "threadId": thread_id,
                    "itemsView": "full",
                    "limit": 100,
                    "cursor": cursor,
                },
            )
            for turn in page["data"]:
                if any(
                    item.get("type") == "userMessage" and item.get("clientId") == dispatch_id
                    for item in turn["items"]
                ):
                    matches[turn["id"]] = turn
            cursor = page.get("nextCursor")
            if not cursor:
                break
        # A missing match cannot prove that an in-flight request will never take effect.
        # Repeated client IDs are not a provider idempotency guarantee either.
        if len(matches) != 1:
            return DispatchEvidence("unknown")
        turn = next(iter(matches.values()))
        state = {
            "inProgress": "running",
            "completed": "completed",
            "interrupted": "interrupted",
            "failed": "failed",
        }.get(turn["status"], "unknown")
        return DispatchEvidence(state, turn["id"])

    async def close(self):
        await self.rpc.close()
