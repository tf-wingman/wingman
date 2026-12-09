"""Claude adapter model aliases must preserve the requested model version."""

import pytest
from hangar.coding_agent_connector.claude import ClaudeCode
from hangar.coding_agent_connector.types import Session, UnsupportedSetting


async def test_claude_acp_settings_use_observed_model_version(tmp_path):
    model = {
        "id": "model",
        "currentValue": "default",
        "options": [{"value": "default"}, {"value": "sonnet", "name": "Sonnet 5.5"}],
    }
    effort = {
        "id": "effort",
        "currentValue": "default",
        "options": [{"value": "default"}, {"value": "low"}],
    }

    class ACP:
        on_notification = None

        async def call(self, method, params):
            assert method == "session/set_config_option"
            assert params["sessionId"] == "native"
            for option in (model, effort):
                if option["id"] == params["configId"]:
                    option["currentValue"] = params["value"]
            return {"configOptions": [model, effort]}

    connector = ClaudeCode(ACP(), {})
    session = Session("native", tmp_path, [model, effort])
    effective = await connector.settings(session, model="claude-sonnet-5-5", effort="low")
    assert effective == {"model": "claude-sonnet-5-5", "effort": "low"}
    assert session.value("model") == "sonnet"
    with pytest.raises(UnsupportedSetting, match="claude-sonnet-5-2"):
        await connector.settings(session, model="claude-sonnet-5-2", effort="low")
