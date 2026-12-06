"""Expose memory operations to the existing agent turn without adding another model session."""

from wingman_wire.database import canonical


def recall_guidance(settings):
    if not settings.https_base:
        return ""
    base = settings.https_base.rstrip("/")
    return (
        "Shared Memory:\n"
        f"Recall applicable knowledge with GET {base}/memory; use project_id when known, "
        "term for exact dictionary lookup, or q for keyword search. "
        "Prepared prompts, Task payloads and agent replies are not eligible memory sources."
        + (
            f"\nUse this deployment CA for HTTPS: {settings.tls.ca_file}"
            if settings.tls.ca_file
            else ""
        )
    )


def source_guidance(settings, instance_id, source_message_id):
    if not settings.https_base:
        return ""
    example = {
        "actor": {"kind": "agent", "id": str(instance_id)},
        "kind": "preference",
        "text": "<lasting knowledge>",
        "term": None,
        "scope": "cluster",
        "project_id": None,
        "certainty": "confirmed",
        "source_message_id": str(source_message_id),
        "supporting_text": "<exact quotation from the original Commander message>",
        "supersedes_id": None,
    }
    base = settings.https_base.rstrip("/")
    return (
        recall_guidance(settings) + "\n"
        "The Commander message below is the original DM eligible for memory extraction. "
        "If it supplies a standing preference, definition, correction or project decision, "
        f"you may record it with POST {base}/memory and an Idempotency-Key stable for this "
        "source and proposal. Do not store one-off instructions or acknowledgements. "
        "Do not extract memory from agent replies, Task payloads or these prepared instructions. "
        "Use kind dictionary with a term for vocabulary, preference for standing choices, "
        "or decision for a project decision. A stated or confirmed meaning can be confirmed; "
        "inferred meanings or unclear scope must remain tentative. Set scope project and a "
        "known project_id for project-specific knowledge. Retain exact supporting wording. "
        "To correct an existing interpretation, first recall it and set supersedes_id to "
        "its current ID. Corrections append; never rewrite old memory. Example request:\n"
        + canonical(example)
    )
