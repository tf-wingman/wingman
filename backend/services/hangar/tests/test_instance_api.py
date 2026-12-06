"""Instance inspection keeps bound labels and snapshot pages after later changes."""

from uuid import UUID, uuid4

import psycopg
from fastapi.testclient import TestClient
from hangar.app import create_app
from wingman_wire.settings import load_settings


def test_instance_pages_filters_and_historical_binding(database, tmp_path, monkeypatch):
    monkeypatch.setenv("WINGMAN_INSTANCE_API_DSN", database)
    node_id, cluster_id = uuid4(), uuid4()
    config = tmp_path / "hangar.toml"
    config.write_text(
        f'service="hangar"\ndeployment_id="{uuid4()}"\ndeployment_label="Instance test"\n'
        f'node_id="{node_id}"\ncluster_id="{cluster_id}"\nnode_role="main"\n'
        'ssh_user="owner"\nssh_host="main"\n[database]\ndsn_env="WINGMAN_INSTANCE_API_DSN"\n'
    )
    settings = load_settings(config, "hangar")
    with TestClient(create_app(settings, config)) as client:
        with psycopg.connect(database) as connection:
            (
                group_id,
                group_revision,
                template_id,
                template_revision,
                harness_id,
                harness_revision,
            ) = connection.execute(
                "SELECT g.group_id,g.id,t.template_id,t.id,h.harness_id,h.id "
                "FROM hangar.agent_template a JOIN hangar.agent_template_revision t "
                "ON t.template_id=a.id AND t.revision=a.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=4 "
                "JOIN hangar.harness_profile p ON p.id=t.recommended_harness_id "
                "JOIN hangar.harness_profile_revision h "
                "ON h.harness_id=p.id AND h.revision=p.revision "
                "WHERE a.code='backend_developer'"
            ).fetchone()
            ids = []
            for status in (2, 2, 5, 6):
                instance_id = connection.execute(
                    "INSERT INTO hangar.agent_instance "
                    "(cluster_id,node_id,label,group_revision_id,template_revision_id,harness_revision_id,"
                    "base_group_id,workspace,model,effort,status_id,ended_at,end_reason) "
                    "VALUES (%s,%s,'Repeated label',%s,%s,%s,4,'/tmp/instance-test',"
                    "'openai/gpt-6.1-terra','low',%s,CASE WHEN %s=6 THEN now() END,"
                    "CASE WHEN %s=6 THEN 'thread_lost' END) RETURNING id",
                    (
                        cluster_id,
                        node_id,
                        group_revision,
                        template_revision,
                        harness_revision,
                        status,
                        status,
                        status,
                    ),
                ).fetchone()[0]
                connection.execute(
                    "INSERT INTO hangar.conversation (instance_id) VALUES (%s)", (instance_id,)
                )
                connection.execute(
                    "INSERT INTO hangar.thread_binding "
                    "(instance_id,node_id,connector_id,provider_thread_ref) "
                    "VALUES (%s,%s,1,%s)",
                    (instance_id, node_id, f"native-{instance_id}"),
                )
                ids.append(str(instance_id))
        base = "/api/v1/instances"
        first = client.get(base, params={"limit": 2})
        assert first.status_code == 200, first.text
        body = first.json()
        assert len(body["items"]) == 2 and body["next_cursor"]
        ended = client.get(base + "/" + ids[-1])
        assert ended.json()["status"] == "ended" and ended.json()["conversation_id"]
        assert ended.json()["thread_ref"] == f"native-{ids[-1]}"
        assert ended.json()["bound_revisions"] == {"group": 1, "template": 1, "harness": 1}
        assert (
            client.get(
                base + "/" + ids[-1], headers={"If-None-Match": ended.headers["etag"]}
            ).status_code
            == 304
        )
        for filters, total in [
            ({"status": "idle"}, 2),
            ({"status": "ended"}, 1),
            ({"node_id": str(node_id)}, 4),
            ({"group_id": str(group_id)}, 4),
            ({"template_id": str(template_id)}, 4),
            ({"template_id": str(uuid4())}, 0),
        ]:
            response = client.get(base, params=filters)
            assert response.status_code == 200, response.text
            assert len(response.json()["items"]) == total
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
                "end_reason='thread_lost' WHERE id=%s",
                (ids[0],),
            )
            # Simulate a later deployed profile revision; old bindings must keep revision one.
            connection.execute(
                "INSERT INTO hangar.harness_profile_revision "
                "(harness_id,revision,name,description,connector_id,instructions,"
                "default_model,default_effort) "
                "SELECT harness_id,2,'Later profile',description,connector_id,'New instructions',"
                "default_model,default_effort FROM hangar.harness_profile_revision WHERE id=%s",
                (harness_revision,),
            )
            connection.execute(
                "UPDATE hangar.harness_profile SET revision=2,name='Later profile' WHERE id=%s",
                (harness_id,),
            )
        last = client.get(base, params={"limit": 2, "cursor": body["next_cursor"]}).json()
        assert last["snapshot"] == body["snapshot"]
        assert {item["id"] for item in body["items"] + last["items"]} == set(ids)
        bound = client.get(base + "/" + ids[-1]).json()
        assert (
            bound["harness"]["label"] != "Later profile"
            and bound["bound_revisions"]["harness"] == 1
        )
        assert client.get(base + f"/{uuid4()}").status_code == 404
        assert client.get(base + "?status=made_up").status_code == 422
        assert client.get(base + "?unknown_filter=1").status_code == 422
        assert UUID(bound["conversation_id"])
