"""The native process inherits coding-tool configuration without the Hangar database DSN."""

import sys

import psycopg
import tomlkit
from fastapi.testclient import TestClient
from hangar.app import create_app
from hangar.coding_agent_connector.opencode import OpenCode


def test_server_database_variable_is_absent_from_actual_child_process(
    creation_job, database, tmp_path, monkeypatch
):
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
            "end_reason='test_not_executed' WHERE id=%s",
            (creation_job.instance_id,),
        )
    monkeypatch.setenv("WINGMAN_TEST_TOOL_SETTING", "preserved")
    probe = tmp_path / "native_probe.py"
    probe.write_text(
        "import json,os,sys\n"
        "for raw in sys.stdin:\n"
        " frame=json.loads(raw)\n"
        " result={'protocolVersion':1,'_meta':{"
        f"'saw_database':{creation_job.settings.database.dsn_env!r} in os.environ,"
        "'kept_tool_setting':os.environ.get('WINGMAN_TEST_TOOL_SETTING')=='preserved'}}\n"
        " print(json.dumps({'jsonrpc':'2.0','id':frame['id'],'result':result}),flush=True)\n"
    )
    original = OpenCode.start

    async def start(cls, workspace, **kwargs):
        return await original(workspace, command=[sys.executable, str(probe)], **kwargs)

    monkeypatch.setattr(OpenCode, "start", classmethod(start))
    config = tmp_path / "hangar.toml"
    config.write_text(
        tomlkit.dumps(creation_job.settings.model_dump(mode="json", exclude_none=True))
    )
    app = create_app(creation_job.settings, config)
    with TestClient(app) as client:
        provider = client.portal.call(app.state.runtime.provider, tmp_path)
        assert provider.info["_meta"] == {"saw_database": False, "kept_tool_setting": True}
