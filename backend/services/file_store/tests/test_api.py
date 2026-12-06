import hashlib
import io
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from file_store.app import create_app
from jsonschema import Draft202012Validator
from PIL import Image
from wingman_wire.settings import load_settings


@pytest.fixture(params=["disk", "s3"])
def api(request, database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_FILE_API_DSN", database)
    path = tmp_path / "files.toml"
    storage = f'backend="disk"\ndirectory="{tmp_path / "objects"}"\n'
    if request.param == "s3":
        s3 = request.getfixturevalue("s3")
        storage = (
            f'backend="s3"\nbucket="{s3.bucket}"\n'
            f'endpoint="{s3.client.meta.endpoint_url}"\n'
            f'directory="{tmp_path / "staging"}"\n'
            'access_key_env="WINGMAN_S3_TEST_ACCESS"\n'
            'secret_key_env="WINGMAN_S3_TEST_SECRET"\n'
        )
    path.write_text(
        f'service="file_store"\ndeployment_id="{uuid4()}"\n'
        'deployment_label="File API"\npreview_byte_cap=32\n'
        '[database]\ndsn_env="WINGMAN_FILE_API_DSN"\n[storage]\n' + storage
    )
    app = create_app(load_settings(path, "file_store"), path)
    with TestClient(app) as client:
        yield client, app


def put(client, value, **kwargs):
    hash = hashlib.sha256(value).hexdigest()
    response = client.put(f"/api/v1/files/{hash}/content", content=value, **kwargs)
    assert response.status_code in (200, 201), response.text
    return hash, response


def test_upload_download_preview_and_config(api):
    client, app = api
    data = b"The opening balance is 100.\n" * 10
    hash, response = put(client, data)
    assert response.status_code == 201
    assert put(client, data)[1].status_code == 200
    assert client.head(f"/api/v1/files/{hash}/content").status_code == 200
    assert client.head(f"/api/v1/files/{'a' * 64}/content").status_code == 404
    wrong = client.put(f"/api/v1/files/{hash}/content", content=b"wrong")
    assert wrong.status_code == 422
    assert wrong.json()["code"] == "checksum_mismatch"
    detail = client.get(f"/api/v1/files/{hash}").json()
    assert detail["alias_count"] == 0
    assert detail["display_name"] == hash
    listing = client.get("/api/v1/files")
    assert (
        client.get("/api/v1/files", headers={"If-None-Match": listing.headers["etag"]}).status_code
        == 304
    )
    preview = client.get(f"/api/v1/files/{hash}/preview").json()
    assert preview["truncated"]
    assert preview["text"].encode() == data[:32]
    download = client.get(
        f"/api/v1/files/{hash}/content", params={"filename": '../../ledger\r\n".csv'}
    )
    assert download.content == data
    assert download.headers["x-content-hash"] == hashlib.sha256(download.content).hexdigest()
    assert download.headers["content-length"] == str(len(data))
    assert ".." not in download.headers["content-disposition"]
    assert "\r" not in download.headers["content-disposition"]
    assert download.headers["x-hash-algorithm"] == "sha256"
    config = client.get("/api/v1/config")
    patch = client.patch(
        "/api/v1/config",
        json={
            "actor": {"kind": "commander"},
            "target": config.json()["target"],
            "changes": {"preview_byte_cap": 16},
        },
        headers={"If-Match": config.headers["etag"], "Idempotency-Key": "cap"},
    )
    assert patch.status_code == 200
    assert len(client.get(f"/api/v1/files/{hash}/preview").json()["text"].encode()) == 16
    metrics = client.get("/api/v1/commander").json()
    assert {item["code"]: item["value"] for item in metrics["metrics"]} == {
        "object_count": 1,
        "logical_bytes": len(data),
        "available_originals": 1,
    }
    assert len(metrics["daily"]) == 7
    available = next(item for item in metrics["metrics"] if item["code"] == "available_originals")
    assert available["drill_down"]["query"] == {"availability": "available"}
    newest_day = metrics["daily"][-1]["metrics"][0]
    matching_day = client.get("/api/v1/files", params=newest_day["drill_down"]["query"]).json()
    assert len(matching_day["items"]) == newest_day["value"]
    schema = client.get("/api/v1/openapi.json").json()
    Draft202012Validator(schema | {"$ref": "#/components/schemas/CommanderView"}).validate(metrics)
    assert not list(app.state.staging.iterdir())


def test_alias_filters_and_snapshot_paging(api, database):
    client, app = api
    hashes = [put(client, value)[0] for value in (b"first", b"second", b"third")]
    with psycopg.connect(database) as connection:
        connection.execute("CREATE TABLE hangar.file_api_fixture (id uuid,hash text,filename text)")
        connection.execute(
            "CREATE OR REPLACE VIEW hangar.attachment_reference "
            "AS SELECT * FROM hangar.file_api_fixture"
        )
        for hash, name in ((hashes[0], "a.txt"), (hashes[0], "b.txt"), (hashes[1], "a.txt")):
            connection.execute(
                "INSERT INTO hangar.file_api_fixture VALUES (%s,%s,%s)", (uuid4(), hash, name)
            )
    client.portal.call(app.state.catalog.reconcile_aliases)
    match = client.get("/api/v1/files", params={"name": "a.txt", "sort": "bytes"}).json()
    assert {row["hash"] for row in match["items"]} == set(hashes[:2])
    names = client.get(f"/api/v1/files/{hashes[0]}/names").json()
    assert names["items"] == [{"filename": "a.txt"}, {"filename": "b.txt"}]
    first = client.get("/api/v1/files", params={"sort": "bytes", "limit": 1}).json()
    put(client, b"new row")
    rows = first["items"]
    cursor = first["next_cursor"]
    while cursor:
        page = client.get(
            "/api/v1/files", params={"sort": "bytes", "limit": 1, "cursor": cursor}
        ).json()
        rows.extend(page["items"])
        cursor = page["next_cursor"]
    assert {row["hash"] for row in rows} == set(hashes)
    wrong = client.get("/api/v1/files", params={"sort": "-bytes", "cursor": first["next_cursor"]})
    assert wrong.status_code == 422
    assert client.get("/api/v1/files", params={"limit": 101}).status_code == 422


def test_active_content_and_invalid_rasters_preserve_original_download(api):
    client, app = api
    hash, _ = put(client, b"<script>doSomething()</script>", headers={"Content-Type": "text/html"})
    assert client.get(f"/api/v1/files/{hash}/preview").json()["kind"] == "metadata"
    assert client.get(f"/api/v1/files/{hash}/content").status_code == 200
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, format="PNG")
    hash, _ = put(client, buffer.getvalue())
    assert client.get(f"/api/v1/files/{hash}/preview").json()["state"] == "oversized"
    assert client.get(f"/api/v1/files/{hash}/content").content == buffer.getvalue()


def test_unavailable_original_retains_catalog_and_logical_bytes(api):
    client, app = api
    data = b"available then missing"
    hash, _ = put(client, data)
    storage = app.state.catalog.storage
    if hasattr(storage, "path"):
        storage.path(hash).unlink()
    else:
        storage.client.delete_object(Bucket=storage.bucket, Key=storage.locator(hash))
    assert client.get(f"/api/v1/files/{hash}/content").status_code == 503
    row = client.get(f"/api/v1/files/{hash}").json()
    assert row["availability"] == "unavailable"
    metrics = client.get("/api/v1/commander").json()
    assert {item["code"]: item["value"] for item in metrics["metrics"]} == {
        "object_count": 1,
        "logical_bytes": len(data),
        "available_originals": 0,
    }
