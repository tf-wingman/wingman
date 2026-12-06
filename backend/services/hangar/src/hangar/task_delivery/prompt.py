"""Build each worker's input from the exact dispatch committed by Formation."""

from wingman_wire.database import canonical
from wingman_wire.protocol import Dispatch


def attachment_refs(frame: Dispatch):
    entries = list(frame.history)
    payloads = [frame.payload]
    if frame.handoff:
        handoff = frame.handoff
        payloads.extend(
            [handoff.frozen_scope.payload, handoff.submission.payload]
            + [entry.payload for entry in (handoff.findings, handoff.fix) if entry]
            + [entry.payload for entry in handoff.intervening_entries]
        )
        entries.extend(
            [
                handoff.submission,
                *[entry for entry in (handoff.findings, handoff.fix) if entry],
                *handoff.intervening_entries,
            ]
        )
    # The handoff payloads are already represented above; history is separate ordered context.
    payloads.extend(entry.payload for entry in frame.history)
    attachments = [attachment for payload in payloads for attachment in payload.attachments]
    for entry in entries:
        if entry.amendment and entry.amendment.attachments is not None:
            attachments.extend(entry.amendment.attachments)
    return attachments


def instructions(frame: Dispatch, *, tested: bool, files=(), file_store_url=None, ca_file=None):
    links = {}
    if frame.role == "assignee":
        kind = "submitted" if tested else "done"
        action = "Perform the initial work described in the Task payload."
        alternative = 'If the Task is unachievable, use kind "failed" and explain why.'
    elif frame.role == "tester":
        subject = frame.handoff.fix or frame.handoff.submission
        links = {"evaluated_submission_id": str(subject.id)}
        kind = "done"
        action = (
            f"Test submission {subject.id} against the frozen requirements. "
            "Record the test result in comment. Check the submitted correction when present. "
            "This is a Tester turn, including when you also hold another role on this Task."
        )
        alternative = (
            'If you find issues, use kind "findings_submitted" and describe them for the Fixer. '
            "Keep the same evaluated_submission_id for either verdict. "
            "Yield the turn after reporting findings; do not begin a Fixer turn yourself."
        )
    else:
        links = {"findings_entry_id": str(frame.handoff.findings.id)}
        kind = "fix_submitted"
        action = "Correct the submitted work to address the supplied findings."
        alternative = 'If the Task is unachievable, use kind "failed" and explain why.'
    decision = {"kind": kind, "payload": {"comment": "your result", "attachments": []}}
    if links:
        decision["links"] = links
    context = {"payload": frame.payload.model_dump(mode="json")}
    if frame.handoff:
        context["handoff"] = frame.handoff.model_dump(mode="json")
    if frame.history:
        context["history"] = [entry.model_dump(mode="json") for entry in frame.history]
    if files:
        context["local_attachments"] = list(files)
    if file_store_url:
        context["artifact_upload"] = {
            "method": "PUT",
            "url": file_store_url.rstrip("/") + "/files/{sha256}/content",
            "body": "Exact file bytes, after computing SHA-256",
            "ca_file": str(ca_file) if ca_file else None,
        }
    return (
        f"Task ID: {frame.task_id}\nActing role: {frame.role}\n"
        f"Start dispatch: {frame.dispatch_id}\n\n"
        "Task input:\n"
        + canonical(context)
        + "\n\n"
        + action
        + "\nWhen you finish, reply with only one JSON object describing your explicit "
        "decision, using this structure and the supplied source links: "
        + canonical(decision)
        + "\n"
        + alternative
        + '\nIf you must pause, use kind "paused" and state what you need in comment.'
        + "\nAttach produced files only after a successful File Store upload. "
        "Use {hash,filename} references in payload.attachments; a workspace path is not a hash."
        + "\nDo the requested work before returning the outcome. "
        "Do not call Formation to submit this final outcome yourself; "
        "Hangar records your exact result and calls its API."
    )
