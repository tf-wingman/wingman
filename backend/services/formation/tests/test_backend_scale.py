"""Read 10,000 stored records through each service with bounded, stable pages."""

import hashlib
import json
from contextlib import ExitStack
from time import monotonic
from uuid import uuid4

import psycopg
import tomlkit
from fastapi.testclient import TestClient
from file_store.app import create_app as create_file_store
from file_store.file_storage.storage import DiskStorage
from hangar.app import create_app as create_hangar
from wingman_wire.settings import Settings

COUNT = 10_000


def populate(database, agents, root):
    storage = DiskStorage(root)
    records = []
    for index in range(COUNT):
        content = f"Scale proof {index}\n".encode()
        digest = hashlib.sha256(content).hexdigest()
        path = storage.path(digest)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        records.append((index, digest, len(content)))
    with psycopg.connect(database) as connection:
        connection.execute(
            "CREATE TEMP TABLE scale_record (ordinal integer,hash text,bytes bigint,"
            "agent_id uuid DEFAULT uuidv7(),task_id uuid DEFAULT uuidv7(),"
            "conversation_id uuid DEFAULT uuidv7()) ON COMMIT DROP"
        )
        with connection.cursor().copy("COPY scale_record (ordinal,hash,bytes) FROM STDIN") as copy:
            for record in records:
                copy.write_row(record)
        connection.execute(
            "INSERT INTO file_store.stored_file "
            "(hash,bytes,media_type,backend_locator,availability_id) "
            "SELECT hash,bytes,'text/plain',left(hash,2)||'/'||hash,1 FROM scale_record"
        )
        connection.execute(
            "INSERT INTO hangar.agent_instance "
            "(id,cluster_id,node_id,label,group_revision_id,template_revision_id,"
            "harness_revision_id,base_group_id,workspace,model,effort,status_id) "
            "SELECT r.agent_id,a.cluster_id,a.node_id,'Scale worker '||r.ordinal,"
            "a.group_revision_id,a.template_revision_id,a.harness_revision_id,4,"
            "a.workspace,a.model,a.effort,2 FROM scale_record r "
            "CROSS JOIN hangar.agent_instance a WHERE a.id=%s",
            (agents.drone,),
        )
        connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "SELECT agent_id,%s,1,'scale-fixture-'||agent_id FROM scale_record",
            (agents.settings.node_id,),
        )
        connection.execute(
            "INSERT INTO formation.task "
            "(id,project_id,creator_id,original_payload,effective_payload,latest_sequence) "
            "SELECT task_id,%s,%s,payload,payload,1 FROM (SELECT r.*,"
            "jsonb_build_object('title','Scale Task '||ordinal,"
            "'description','Read-only load fixture','attachments',"
            "jsonb_build_array(jsonb_build_object('hash',hash,"
            "'filename','scale-'||ordinal||'.txt'))) AS payload FROM scale_record r) q",
            (agents.project_id, agents.manager),
        )
        connection.execute(
            "INSERT INTO formation.worker_binding "
            "(task_id,agent_id,node_id,agent_label,node_label) "
            "SELECT r.task_id,r.agent_id,a.node_id,a.label,'owner@main' "
            "FROM scale_record r JOIN hangar.agent_instance a ON a.id=r.agent_id"
        )
        connection.execute(
            "INSERT INTO formation.task_role (task_id,role_id,worker_binding_id) "
            "SELECT b.task_id,1,b.id FROM formation.worker_binding b "
            "JOIN scale_record r ON r.task_id=b.task_id"
        )
        connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,to_status_id,payload) "
            "SELECT t.id,1,1,2,%s,1,t.original_payload FROM formation.task t "
            "JOIN scale_record r ON r.task_id=t.id",
            (agents.manager,),
        )
        connection.execute(
            "INSERT INTO formation.task_attachment "
            "(task_entry_id,hash,filename,position) "
            "SELECT e.id,r.hash,'scale-'||r.ordinal||'.txt',0 FROM scale_record r "
            "JOIN formation.task_entry e ON e.task_id=r.task_id"
        )
        connection.execute(
            "INSERT INTO hangar.conversation (id,instance_id,latest_sequence,latest_at) "
            "SELECT conversation_id,agent_id,1,now() FROM scale_record"
        )
        connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,text,task_id) "
            "SELECT conversation_id,1,1,3,'scaleproof '||ordinal,task_id FROM scale_record"
        )
        template = connection.execute(
            "SELECT t.template_id FROM hangar.agent_instance a "
            "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
            "WHERE a.id=%s",
            (agents.drone,),
        ).fetchone()[0]
    return records, template


def collect(client, route, *, params=None, identity="id"):
    query, found, snapshot, pages = {"limit": 100, **(params or {})}, set(), None, 0
    started = monotonic()
    while True:
        response = client.get(route, params=query)
        assert response.status_code == 200, response.text[:500]
        body = response.json()
        snapshot = snapshot or body["snapshot"]
        assert body["snapshot"] == snapshot and len(body["items"]) <= 100
        identifiers = [row[identity] for row in body["items"]]
        assert len(set(identifiers)) == len(identifiers) and not found.intersection(identifiers)
        found.update(identifiers)
        pages += 1
        if not body["next_cursor"]:
            return found, {"pages": pages, "seconds": monotonic() - started, "snapshot": snapshot}
        query["cursor"] = body["next_cursor"]


def test_three_service_reads_at_ten_thousand_records(
    formation_client, project_agents, database, tmp_path
):
    agents, formation = project_agents, formation_client
    assert (
        formation.post(
            "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project"}
        ).status_code
        == 201
    )
    records, template = populate(database, agents, tmp_path / "objects")
    with ExitStack() as stack:
        hangar_config = tmp_path / "hangar.toml"
        hangar_config.write_text(
            tomlkit.dumps(agents.settings.model_dump(mode="json", exclude_none=True))
        )
        hangar = stack.enter_context(TestClient(create_hangar(agents.settings, hangar_config)))
        file_settings = Settings(
            service="file_store",
            deployment_id=uuid4(),
            deployment_label="Scale fixture",
            database={"dsn_env": "WINGMAN_FORMATION_TEST_DSN"},
            storage={"directory": str(tmp_path / "objects")},
        )
        file_config = tmp_path / "file-store.toml"
        file_config.write_text(
            tomlkit.dumps(file_settings.model_dump(mode="json", exclude_none=True))
        )
        files = stack.enter_context(TestClient(create_file_store(file_settings, file_config)))
        tasks, task_stats = collect(formation, "/api/v1/tasks")
        instances, instance_stats = collect(
            hangar, "/api/v1/instances", params={"template_id": str(template)}
        )
        conversations, conversation_stats = collect(
            hangar, "/api/v1/conversations", params={"q": "scaleproof"}
        )
        hashes, file_stats = collect(files, "/api/v1/files", identity="hash")
        assert len(tasks) == len(conversations) == len(hashes) == COUNT
        assert len(instances) == COUNT + 1
        assert hashes == {record[1] for record in records}
        board = formation.get("/api/v1/board").json()
        assert sum(lane["total"] for lane in board["lanes"]) == COUNT
        assert all(len(lane["items"]) <= 100 for lane in board["lanes"])
        report = formation.get("/api/v1/reports", params={"snapshot": board["snapshot"]}).json()
        assert sum(row["count"] for row in report["status_counts"]) == COUNT
        assert report["cohort_size"] == 0
        assert (
            files.get(f"/api/v1/files/{records[-1][1]}/content").content
            == f"Scale proof {COUNT - 1}\n".encode()
        )
        assert hangar.get("/api/v1/instances?limit=101").status_code == 422
        assert formation.get("/api/v1/tasks?limit=101").status_code == 422
        assert files.get("/api/v1/files?limit=101").status_code == 422
    (tmp_path / "scale-qualification.json").write_text(
        json.dumps(
            {
                "records_per_domain": COUNT,
                "tasks": task_stats,
                "instances": instance_stats,
                "conversations": conversation_stats,
                "files": file_stats,
                "transport": "ASGI",
            },
            indent=2,
        )
    )
