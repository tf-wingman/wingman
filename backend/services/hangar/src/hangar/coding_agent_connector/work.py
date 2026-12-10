"""Bounded display evidence from an observed parent turn."""

import re
from difflib import unified_diff
from itertools import islice
from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.models import WireModel

MAX_ITEMS = 32
MAX_FILES = 16
EXCERPT_BYTES = 4096
CONTROL = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|"
    r"[PX^_][^\x1b]*(?:\x1b\\)|[@-_])|[\x00-\x08\x0b-\x1f\x7f-\x9f]"
)
STATES = {
    "pending": "pending",
    "in_progress": "running",
    "inProgress": "running",
    "completed": "completed",
    "failed": "failed",
    "declined": "declined",
    "cancelled": "interrupted",
    "interrupted": "interrupted",
}


def clean(value, limit):
    if not isinstance(value, str):
        return None
    text = CONTROL.sub("", value[:limit]).encode()[:limit].decode(errors="ignore")
    return text + ("…" if len(value.encode()) > limit else "")


class WorkFile(WireModel):
    path: str
    change: Literal["created", "modified", "deleted"] | None = None
    diff: str | None = None


class WorkItem(WireModel):
    id: str
    kind: Literal["files", "command"]
    state: Literal[
        "pending", "running", "completed", "failed", "declined", "interrupted", "unknown"
    ]
    files: list[WorkFile] = Field(default_factory=list)
    omitted_files: int = 0
    command: str | None = None
    exit_code: int | None = None
    output: str | None = None


class WorkSummary(WireModel):
    request_id: UUID
    files_changed: int
    commands: int
    file_operations: int
    failed: int
    omitted: int
    current: str | None = None
    paths: list[str] = Field(default_factory=list)


class WorkReport(WireModel):
    request_id: UUID
    items: list[WorkItem]
    omitted: int = 0

    def summary(self):
        current = next(
            (item for item in reversed(self.items) if item.state in ("pending", "running")), None
        )
        paths = list(
            dict.fromkeys(
                file.path for item in self.items if item.state == "completed" for file in item.files
            )
        )
        return WorkSummary(
            request_id=self.request_id,
            files_changed=len(paths),
            paths=paths[:MAX_FILES],
            commands=sum(item.kind == "command" for item in self.items),
            file_operations=sum(item.kind == "files" for item in self.items),
            failed=sum(item.state == "failed" for item in self.items),
            omitted=self.omitted + sum(item.omitted_files for item in self.items),
            current=(
                current.command
                or ("Running command" if current.kind == "command" else "Editing files")
            )
            if current
            else None,
        )


class WorkCapture:
    def __init__(self, request_id):
        self.request_id = request_id
        self.items = {}
        self.omitted = set()

    def report(self, *, settled=False):
        if not self.items:
            return None
        items = [
            item.model_copy(update={"state": "unknown"})
            if settled and item.state in ("pending", "running")
            else item
            for item in self.items.values()
        ]
        return WorkReport(request_id=self.request_id, items=items, omitted=len(self.omitted))

    def observe(self, item_id, parse, payload, workspace):
        if not isinstance(item_id, str) or not 0 < len(item_id) <= 256:
            return
        previous = self.items.get(item_id)
        if previous is None and item_id in self.omitted:
            return
        if previous is None and len(self.items) >= MAX_ITEMS and len(self.omitted) >= 256:
            return
        try:
            item = parse(item_id, payload, workspace, previous)
        except AttributeError, KeyError, TypeError, ValueError:
            return
        if item is None:
            return
        if previous is None and len(self.items) >= MAX_ITEMS:
            self.omitted.add(item_id)
            return
        if previous and previous.state in ("completed", "failed", "declined", "interrupted"):
            if item.state in ("pending", "running", "unknown"):
                return
        self.items[item_id] = item


def display_path(path, workspace):
    if not isinstance(path, str) or not path:
        return None
    prefix = str(workspace).rstrip("/") + "/"
    return clean(path.removeprefix(prefix), 512)


def codex_item(item_id, item, workspace, previous):
    kind = item.get("type")
    state = STATES.get(item.get("status"), "unknown")
    if kind == "commandExecution":
        exit_code = item.get("exitCode")
        return WorkItem(
            id=item_id,
            kind="command",
            state="failed" if type(exit_code) is int and exit_code != 0 else state,
            command=clean(item.get("command"), 512) or (previous.command if previous else None),
            exit_code=exit_code
            if type(exit_code) is int
            else previous.exit_code
            if previous
            else None,
            output=clean(item.get("aggregatedOutput"), EXCERPT_BYTES)
            or (previous.output if previous else None),
        )
    if kind != "fileChange":
        return None
    changes = item.get("changes") or []
    files = [
        WorkFile(
            path=path,
            change={"add": "created", "update": "modified", "delete": "deleted"}.get(
                (change.get("kind") or {}).get("type")
            ),
            diff=clean(change.get("diff"), EXCERPT_BYTES),
        )
        for change in changes[:MAX_FILES]
        if (path := display_path(change.get("path"), workspace))
    ]
    return WorkItem(
        id=item_id,
        kind="files",
        state=state,
        files=files or (previous.files if previous else []),
        omitted_files=max(0, len(changes) - MAX_FILES)
        if changes
        else (previous.omitted_files if previous else 0),
    )


def acp_item(item_id, update, workspace, previous):
    kind = {"edit": "files", "delete": "files", "move": "files", "execute": "command"}.get(
        update.get("kind"), previous.kind if previous else None
    )
    if not kind:
        return None
    item = previous or WorkItem(id=item_id, kind=kind, state="unknown")
    state = STATES.get(update.get("status"), item.state)
    content = update.get("content") or []
    if kind == "command":
        arguments = update.get("rawInput") or {}
        command = clean(
            arguments.get("command") or arguments.get("cmd") or update.get("title"), 512
        )
        metadata = (update.get("rawOutput") or {}).get("metadata") or {}
        exit_code = metadata.get("exitCode", metadata.get("exit"))
        if type(exit_code) is not int:
            shell_result = metadata.get("metadata")
            if isinstance(shell_result, dict):
                exit_code = shell_result.get("exit")
        output = next(
            (
                part["content"].get("text")
                for part in content
                if part.get("type") == "content"
                and (part.get("content") or {}).get("type") == "text"
            ),
            None,
        )
        return item.model_copy(
            update={
                "state": "failed" if type(exit_code) is int and exit_code else state,
                "command": command or item.command,
                "exit_code": exit_code if type(exit_code) is int else item.exit_code,
                "output": clean(output, EXCERPT_BYTES) or item.output,
            }
        )

    locations = update.get("locations") or []
    files = {file.path: file for file in item.files}
    for location in locations[:MAX_FILES]:
        if (path := display_path(location.get("path"), workspace)) and path not in files:
            files[path] = WorkFile(path=path)
    for part in content[:MAX_FILES]:
        if part.get("type") != "diff" or not (path := display_path(part.get("path"), workspace)):
            continue
        old, new = part.get("oldText"), part.get("newText")
        if not isinstance(new, str):
            continue
        if old is None:
            patch = "\n".join(f"+{line}" for line in new[:EXCERPT_BYTES].splitlines())
        else:
            before = old[:EXCERPT_BYTES].splitlines()
            after = new[:EXCERPT_BYTES].splitlines()
            patch = "\n".join(islice(unified_diff(before, after, lineterm=""), 128))
        if len(old or "") > EXCERPT_BYTES or len(new) > EXCERPT_BYTES:
            patch += "\n…"
        files[path] = WorkFile(
            path=path,
            change="created" if old is None else "modified",
            diff=clean(patch, EXCERPT_BYTES),
        )
    return item.model_copy(
        update={
            "state": state,
            "files": list(files.values())[:MAX_FILES],
            "omitted_files": max(
                item.omitted_files, len(files) - MAX_FILES, len(locations) - MAX_FILES
            ),
        }
    )
