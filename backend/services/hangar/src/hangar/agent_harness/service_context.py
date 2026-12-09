"""Give each native thread its public service addresses and actor attribution."""

from wingman_wire.database import canonical


def service_guidance(
    settings, instance_id, *, user_facing=False, source_message_id=None, project_turn=None
):
    services = {
        name: {"api": value.rstrip("/"), "openapi": value.rstrip("/") + "/openapi.json"}
        for name, value in (
            ("hangar", settings.https_base),
            ("formation", settings.formation_url),
            ("file_store", settings.file_store_url),
        )
        if value
    }
    if not services:
        return ""
    actor = {"kind": "agent", "id": str(instance_id)}
    context = {"actor": actor, "services": services}
    if settings.tls.ca_file:
        context["ca_file"] = str(settings.tls.ca_file)
    text = (
        "Wingman service APIs:\n"
        + canonical(context)
        + "\nUse the owning service's API to change its records. "
        "Inspect its OpenAPI for request fields and required headers. "
        "Do not write service database tables directly."
    )
    if project_turn is not None and settings.formation_url:
        text += (
            "\nFor a request to create a Project, use "
            f"Idempotency-Key: coding:{project_turn} for POST /projects. "
            "If the Commander also requests managed work, submit the first request with "
            "POST /projects/{project_id}/requests and the same key. "
            "Use your own actor in both commands. Repeat the exact request with the same "
            "key if the response is lost. Report the Project and any delegation failure separately."
        )
    if user_facing and settings.https_base:
        example = {
            "actor": actor,
            "instance_id": str(instance_id),
            "source_message_id": str(source_message_id) if source_message_id else None,
            "kind": "result",
            "text": "<message text; may be empty for files>",
            "attachments": [{"hash": "<stored SHA-256>", "filename": "<original name>"}],
        }
        text += (
            "\nYour final turn text is delivered automatically. To emit a file or a separate "
            f"message now, POST {settings.https_base.rstrip('/')}/chat/outbox with an "
            "Idempotency-Key stable for that output. Upload files to File Store first. "
            "Use source_message_id for a direct reply; omit it for an unsolicited follow-up. "
            "Do not publish your final text twice. Example request:\n" + canonical(example)
        )
    return text
