"""Disposable live File Store with representative and scale acceptance data."""

import hashlib
import io
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import uvicorn
from file_store.app import create_app
from file_store.file_storage.storage import stage_upload
from PIL import Image
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from wingman_db.migrate import migrate
from wingman_wire.settings import load_settings

DIRECTORY = Path(
    os.environ.get("WINGMAN_WEB_TEST_DIR", "/srv/build/wingman-implementation/web")
)
SERVER = os.environ["WINGMAN_TEST_DATABASE_URL"]
NAME = "wingman_web_" + uuid4().hex
DSN = make_conninfo(**(conninfo_to_dict(SERVER) | {"dbname": NAME}))


async def seed(app):
    image = io.BytesIO()
    Image.new("RGB", (48, 32), "#3448a3").save(image, format="PNG")
    files = [
        ("contract.txt", b"Signed agreement.\n" * 6000),
        ("ledger.csv", b"account,balance\ncash,100\n"),
        ("contract.txt", b"A separate contract under the same name."),
        ("reference.png", image.getvalue()),
        ("active.html", b"<script>window.executed = true</script>"),
        (None, b"A valid unreferenced object."),
    ]
    references = []
    for name, value in files:

        async def chunks(value=value):
            yield value

        hash = hashlib.sha256(value).hexdigest()
        staged = await stage_upload(chunks(), app.state.staging, hash, len(value))
        try:
            await app.state.catalog.publish(staged, hash, None)
        finally:
            staged.path.unlink()
        if name:
            references.append((uuid4(), hash, name))
        if name == "ledger.csv":
            references.append((uuid4(), hash, "opening-balances.csv"))
    async with app.state.database.transaction() as connection:
        await connection.execute(
            "CREATE TABLE hangar.web_attachment_fixture "
            "(id uuid PRIMARY KEY,hash text,filename text)"
        )
        await connection.execute(
            "CREATE VIEW hangar.attachment_reference AS "
            "SELECT * FROM hangar.web_attachment_fixture"
        )
        async with connection.cursor() as cursor:
            await cursor.executemany(
                "INSERT INTO hangar.web_attachment_fixture VALUES (%s,%s,%s)",
                references,
            )
        await connection.execute("""
            INSERT INTO file_store.stored_file
                (hash,bytes,media_type,backend_locator,availability_id,first_stored_at)
            SELECT encode(sha256(('archive-' || n)::bytea),'hex'), n+100,
                   'application/octet-stream','fixture-unavailable-' || n,2,
                   now()-interval '1 day' - n*interval '1 second'
            FROM generate_series(1,10000) n
        """)
        await connection.execute("""
            INSERT INTO hangar.web_attachment_fixture (id,hash,filename)
            SELECT uuidv7(),hash,'archive-' || lpad((bytes-100)::text,5,'0') || '.bin'
            FROM file_store.stored_file WHERE availability_id=2
        """)
    await app.state.catalog.reconcile_aliases()


def main():
    with psycopg.connect(SERVER, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(NAME)))
    try:
        migrate(DSN)
        os.environ["WINGMAN_WEB_SERVICE_DSN"] = DSN
        config = DIRECTORY / "file-store.toml"
        config.write_text(
            f'service="file_store"\ndeployment_id="{uuid4()}"\n'
            'deployment_label="Atlantis File Store"\nport=58412\npath_prefix="/files-api"\n'
            'browser_origins=["http://127.0.0.1:58413"]\n'
            '[database]\ndsn_env="WINGMAN_WEB_SERVICE_DSN"\n'
            f'[storage]\nbackend="disk"\ndirectory="{DIRECTORY / NAME}"\n'
            f'[tls]\ncertificate="{DIRECTORY / "certificate.pem"}"\n'
            f'private_key="{DIRECTORY / "key.pem"}"\n'
        )
        settings = load_settings(config, "file_store")
        app = create_app(settings, config)
        service = app.state.service_app
        original = service.router.lifespan_context

        @asynccontextmanager
        async def seeded(inner):
            async with original(inner):
                await seed(inner)
                yield

        # The mounted service owns its lifespan, and the mount delegates to it.
        service.router.lifespan_context = seeded
        app.router.lifespan_context = lambda _: seeded(service)
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=58412,
            ssl_certfile=str(settings.tls.certificate),
            ssl_keyfile=str(settings.tls.private_key),
            access_log=False,
        )
    finally:
        with psycopg.connect(SERVER, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(NAME))
            )


if __name__ == "__main__":
    main()
