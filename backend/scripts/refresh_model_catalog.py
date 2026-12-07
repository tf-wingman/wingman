"""Refresh the packaged OpenCode and Codex choices without running model turns."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from hangar.coding_agent_connector.runtime import ConnectorRuntime

CATALOG = (
    Path(__file__).resolve().parents[1]
    / "services/hangar/src/hangar/agent_registry/model_catalog.json"
)
OPENCODE_ENDPOINTS = {
    "opencode": "https://opencode.ai/inference/v1/models",
    "opencode-go": "https://opencode.ai/inference/go/v1/models",
}
EFFORT_ORDER = {
    effort: index
    for index, effort in enumerate(
        ("default", "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
    )
}


def public_opencode():
    models = {}
    for provider, endpoint in OPENCODE_ENDPOINTS.items():
        request = Request(
            endpoint, headers={"User-Agent": "Wingman/0.1", "Accept": "application/json"}
        )
        with urlopen(request, timeout=20) as response:
            entries = json.load(response)["data"]
        chat = [entry for entry in entries if entry["type"] == "chat"]
        if not chat:
            raise RuntimeError(f"No chat models returned for {provider}")
        for entry in chat:
            reasoning = entry["capabilities"].get("reasoning", {})
            efforts = reasoning.get("effort", [])
            if not efforts and "budget" in reasoning:
                efforts = ["high", "max"]
            if reasoning.get("toggle"):
                efforts = ["none", *efforts]
            models[f"{provider}/{entry['id']}"] = ["default", *efforts]
    return models


async def refresh():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    opencode = public_opencode()
    runtime = ConnectorRuntime()
    with TemporaryDirectory(prefix="wingman-model-catalog-") as directory:
        workspace = Path(directory)
        try:
            codex = await runtime.provider(workspace, connector_id=2)
            openai = {
                row["model"]: row["efforts"]
                for row in codex.supported_settings
                if row["model"].startswith("gpt-")
            }
            if not openai:
                raise RuntimeError("Codex returned no GPT models")
            catalog["codex"]["models"] = openai
            opencode.update(
                (
                    f"openai/{model}",
                    ["default", *(effort for effort in efforts if effort != "ultra")],
                )
                for model, efforts in openai.items()
            )
            tool = await runtime.provider(workspace)
            session = await tool.create_thread(workspace)
            try:
                for model in session.choices("model"):
                    if (
                        model in opencode
                        or model.removesuffix("-fast") in opencode
                        and model.startswith("openai/")
                        or model.startswith("opencode/")
                        and model.endswith("-free")
                    ):
                        await tool.settings(session, model=model, effort=None)
                        opencode[model] = list(session.choices("effort")) or ["default"]
            finally:
                await tool.detach(session)
        finally:
            await runtime.close()
    catalog["opencode"]["models"] = opencode
    # Keep one model per line so refreshes produce readable diffs.
    tools = []
    for connector, tool in catalog.items():
        lines = []
        for model, efforts in sorted(tool["models"].items()):
            ordered = sorted(
                set(efforts), key=lambda effort: (EFFORT_ORDER.get(effort, 99), effort)
            )
            lines.append(f"      {json.dumps(model)}: {json.dumps(ordered)}")
        models = ",\n".join(lines)
        tools.append(
            f'  {json.dumps(connector)}: {{\n    "name": {json.dumps(tool["name"])},\n'
            f'    "models": {{\n{models}\n    }}\n  }}'
        )
    updated = CATALOG.with_suffix(".tmp")
    updated.write_text("{\n" + ",\n".join(tools) + "\n}\n", encoding="utf-8")
    updated.replace(CATALOG)


if __name__ == "__main__":
    asyncio.run(refresh())
