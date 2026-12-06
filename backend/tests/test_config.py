import asyncio
import tomllib
from uuid import uuid4

import pytest
from wingman_wire.config import ConfigManager, view_etag, write_toml
from wingman_wire.errors import ApiError
from wingman_wire.models import ConfigPatch
from wingman_wire.settings import Settings


@pytest.fixture
async def config(db, tmp_path):
    settings = Settings(
        service="formation",
        deployment_id=uuid4(),
        deployment_label="Config test",
        database={"dsn_env": "WINGMAN_TEST_DSN"},
    )
    path = tmp_path / "formation.toml"
    path.write_text(
        'service = "formation"\n# Preserve operator comment\n'
        '[database]\ndsn_env = "WINGMAN_TEST_DSN"\n'
    )
    manager = ConfigManager(db, settings, path)
    await manager.initialize()
    return manager


def patch_for(config, value):
    return ConfigPatch(
        actor={"kind": "commander"}, target=config.target, changes={"dispatch_concurrency": value}
    )


async def test_patch_replay_and_stale_revision(config):
    assert (await config.read())["revision"] == 1
    patch = patch_for(config, 12)
    first = await config.patch(patch, "once", '"1"')
    assert first[0] == 200
    assert first[1]["revision"] == 2
    assert await config.patch(patch, "once", '"1"') == first
    with pytest.raises(ApiError) as error:
        await config.patch(patch_for(config, 13), "stale", '"1"')
    assert error.value.status == 412
    with pytest.raises(ApiError) as error:
        await config.patch(patch_for(config, 13), "once", '"1"')
    assert error.value.status == 409
    text = config.path.read_text()
    assert "# Preserve operator comment" in text
    assert tomllib.loads(text)["dispatch_concurrency"] == 12
    assert config.settings.dispatch_concurrency == 12


async def test_concurrent_revisions_have_one_winner(config):
    results = await asyncio.gather(
        config.patch(patch_for(config, 10), "first", '"1"'),
        config.patch(patch_for(config, 11), "second", '"1"'),
        return_exceptions=True,
    )
    assert sum(isinstance(value, ApiError) for value in results) == 1
    assert (await config.read())["revision"] == 2


async def test_observation_tag_carries_only_its_target_configuration_revision(config):
    body = await config.read()
    body["drift"] = {"different": False, "observed_nodes": [], "unknown_nodes": []}
    original = view_etag(body)
    body["drift"]["different"] = True
    assert view_etag(body) != original
    # A peer observation is not a settings edit, so the saved revision remains usable.
    result = await config.patch(patch_for(config, 12), "observed-config", original)
    assert result[0] == 200 and result[1]["revision"] == 2
    with pytest.raises(ApiError) as caught:
        await config.patch(patch_for(config, 13), "stale-observed-config", original)
    assert caught.value.status == 412
    body["revision"] = 2
    body["target"] = body["target"] | {"id": str(uuid4())}
    with pytest.raises(ApiError) as caught:
        await config.patch(patch_for(config, 13), "foreign-observed-config", view_etag(body))
    assert caught.value.status == 412


async def test_validation_is_atomic_and_secret_values_stay_out(config):
    patch = patch_for(config, 12)
    patch.changes["database"] = "do-not-copy-this-secret"
    with pytest.raises(ApiError) as error:
        await config.patch(patch, "invalid", '"1"')
    assert error.value.status == 422
    assert "do-not-copy" not in error.value.body.model_dump_json()
    assert (await config.read())["revision"] == 1
    async with config.database.transaction() as connection:
        assert (
            await (
                await connection.execute("SELECT count(*) AS n FROM formation.config_change")
            ).fetchone()
        )["n"] == 0


async def test_reconcile_after_file_write_failure(config, monkeypatch):
    import wingman_wire.config as module

    original = module.write_toml
    calls = 0

    def fail_new_revision(path, changes):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Injected disk failure")
        original(path, changes)

    monkeypatch.setattr(module, "write_toml", fail_new_revision)
    status, result = await config.patch(patch_for(config, 17), "recover", '"1"')
    assert status == 202
    assert result["state"] == "pending"
    assert config.settings.dispatch_concurrency == 8
    replacement = ConfigManager(config.database, config.settings, config.path)
    await replacement.initialize()
    status, result = await replacement.patch(patch_for(config, 17), "recover", '"1"')
    assert status == 200
    assert result["results"][0]["effective"] == 17
    assert tomllib.loads(config.path.read_text())["dispatch_concurrency"] == 17


def test_config_write_preserves_an_operator_symlink(tmp_path):
    target = tmp_path / "operator.toml"
    target.write_text('dispatch_concurrency=8\n[database]\ndsn_env="PRIVATE_DSN"\n')
    link = tmp_path / "service.toml"
    link.symlink_to(target)
    write_toml(link, {"dispatch_concurrency": 12})
    assert link.is_symlink()
    assert tomllib.loads(target.read_text())["dispatch_concurrency"] == 12
    assert tomllib.loads(target.read_text())["database"] == {"dsn_env": "PRIVATE_DSN"}
