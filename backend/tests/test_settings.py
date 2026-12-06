from uuid import uuid4

import pytest
from wingman_wire.settings import load_settings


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
