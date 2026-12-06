"""Only the matching parent turn's final answer and measured usage leave Codex."""

import asyncio
from dataclasses import dataclass, field

from hangar.coding_agent_connector.types import TurnResult

SAFETY_CODES = {"cyberPolicy", "bioPolicy", "misalignmentPolicyViolation"}


@dataclass
class ActiveTurn:
    dispatch_id: str
    completed: asyncio.Future
    on_started: object = None
    turn_id: str | None = None
    started: bool = False
    uncertain: bool = False
    messages: dict = field(default_factory=dict)
    usage: dict | None = None
    usage_keys: set = field(default_factory=set)

    def start(self, turn_id):
        if self.turn_id is not None and self.turn_id != turn_id:
            raise ValueError("Codex reported another turn for this request")
        self.turn_id = turn_id
        if not self.started:
            self.started = True
            if self.on_started:
                self.on_started()

    def observe(self, method, params):
        turn = params.get("turn", {})
        reference = params.get("turnId") or turn.get("id")
        if method == "turn/started":
            self.start(reference)
        if not self.turn_id or reference != self.turn_id:
            return
        if method == "item/completed":
            self.item(params["item"])
        elif method == "thread/tokenUsage/updated":
            self.tokens(params["tokenUsage"])
        elif method == "turn/completed" and not self.completed.done():
            for item in turn.get("items", []):
                self.item(item)
            self.completed.set_result(turn)

    def item(self, item):
        if item.get("type") == "agentMessage":
            self.messages[item["id"]] = item

    def tokens(self, usage):
        total, last = usage.get("total", {}), usage.get("last", {})
        key = tuple(total.get(name) for name in ("inputTokens", "outputTokens", "totalTokens"))
        if key in self.usage_keys:
            return
        self.usage_keys.add(key)
        if self.usage is None:
            self.usage = {"inputTokens": 0, "outputTokens": 0}
        for name in self.usage:
            count = last.get(name)
            if type(count) is not int or count < 0 or self.usage[name] is None:
                self.usage[name] = None
            else:
                self.usage[name] += count

    def result(self, turn):
        messages = list(self.messages.values())
        final = [message for message in messages if message.get("phase") == "final_answer"]
        if not final:
            final = [message for message in messages if message.get("phase") is None]
        message = final[-1] if final else None
        error = turn.get("error") or {}
        safety = (
            error.get("codexErrorInfo") in SAFETY_CODES
            if isinstance(error.get("codexErrorInfo"), str)
            else False
        )
        if turn["status"] == "failed" and not safety:
            # Native diagnostics remain provider-private; Hangar records a safe connector error.
            raise RuntimeError("Codex reported a failed turn")
        if turn["status"] not in ("completed", "interrupted", "failed"):
            raise ValueError("Codex did not confirm a terminal turn result")
        return TurnResult(
            message["text"] if message else "",
            "refusal" if safety else "cancelled" if turn["status"] == "interrupted" else "end_turn",
            message["id"] if message else None,
            self.usage,
            safety_stop=safety,
        )
