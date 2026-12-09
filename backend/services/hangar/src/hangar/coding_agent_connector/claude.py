"""Use the Claude Agent SDK adapter through the existing ACP session path."""

import re

from hangar.coding_agent_connector.opencode import OpenCode


class ClaudeCode(OpenCode):
    @classmethod
    async def start(cls, workspace, *, command=None, **options):
        return await super().start(workspace, command=command or ["claude-agent-acp"], **options)

    def _observe(self, method, params):
        metadata = params.get("update", {}).get("_meta") or {}
        if (metadata.get("claudeCode") or {}).get("parentToolUseId"):
            return
        super()._observe(method, params)

    async def settings(self, session, *, model, effort):
        # The adapter selects aliases, but only its advertised display version
        # may satisfy a request for a particular versioned Claude model.
        aliases = {}
        option = session.option("model") or {}
        for item in option.get("options", []):
            name = re.fullmatch(r"(Opus|Fable|Sonnet|Haiku) (\d+)\.(\d+)", item.get("name", ""))
            if name:
                family, major, minor = name.groups()
                aliases[f"claude-{family.lower()}-{major}-{minor}"] = item["value"]
        selected = aliases.get(model, model)
        effective = await super().settings(session, model=selected, effort=effort)
        if model and effective["model"] == selected:
            effective["model"] = model
        return effective
