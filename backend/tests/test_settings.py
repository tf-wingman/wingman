from uuid import uuid4

import pytest
from wingman_wire.settings import ChatAccountSettings, Settings, load_settings


def test_operator_settings_do_not_accept_wrong_service(tmp_path, monkeypatch):
    path = tmp_path / "formation.toml"
    path.write_text(
        f'service = "formation"\ndeployment_id = "{uuid4()}"\n'
        'deployment_label = "Test"\n[database]\ndsn_env = "WINGMAN_TEST_DSN"\n'
    )
    monkeypatch.setenv("WINGMAN_TEST_DSN", "postgresql://user:private@localhost/test")
    settings = load_settings(path, "formation")
    assert "private" not in repr(settings.database.dsn())
    with pytest.raises(ValueError, match="Expected hangar"):
        load_settings(path, "hangar")


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://host/api/v1",
        "https://user:secret@host/api/v1",
        "https://host/api/v1?token=secret",
        "https://host/#fragment",
    ],
)
def test_public_api_endpoint_rejects_credentials_and_query(endpoint):
    from wingman_wire.settings import Settings

    with pytest.raises(ValueError, match="https_base"):
        Settings(
            service="formation",
            deployment_id=uuid4(),
            deployment_label="Test",
            database={"dsn_env": "UNUSED"},
            https_base=endpoint,
        )


def test_chat_credentials_are_environment_references_and_account_bindings_are_distinct(monkeypatch):
    instance_id = uuid4()
    account = ChatAccountSettings(
        instance_id=instance_id,
        platform="telegram",
        external_account_id="12345",
        token_env="WINGMAN_PRIVATE_CHAT_TOKEN",
    )
    with pytest.raises(ValueError, match="unset"):
        account.token()
    monkeypatch.setenv("WINGMAN_PRIVATE_CHAT_TOKEN", "private-chat-value")
    assert account.token().get_secret_value() == "private-chat-value"
    assert "private-chat-value" not in repr(account.token()) + account.model_dump_json()
    common = dict(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Chat test",
        database={"dsn_env": "UNUSED"},
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="owner",
        ssh_host="host",
    )
    assert Settings(**common, chat_accounts=[account]).chat_accounts == [account]
    for duplicate in (
        account.model_copy(update={"instance_id": uuid4()}),
        account.model_copy(update={"external_account_id": "another-bot"}),
    ):
        with pytest.raises(ValueError, match="own account"):
            Settings(**common, chat_accounts=[account, duplicate])
    with pytest.raises(ValueError, match="Only Hangar"):
        Settings(**(common | {"service": "formation"}), chat_accounts=[account])
