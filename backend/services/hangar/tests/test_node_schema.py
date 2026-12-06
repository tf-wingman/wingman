"""Node identity, singleton Main and historical observations survive retirement."""

from uuid import uuid4

import psycopg
import pytest


def add_node(connection, cluster_id, *, host="host", role=2):
    return connection.execute(
        "INSERT INTO hangar.node (cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
        "VALUES (%s,'test',%s,%s,'https://host/hangar',%s) RETURNING id",
        (cluster_id, host, role, host),
    ).fetchone()[0]


def test_active_identity_and_main_cardinality(database):
    cluster_id = uuid4()
    with psycopg.connect(database) as connection:
        connection.execute("INSERT INTO hangar.cluster (id) VALUES (%s)", (cluster_id,))
        main = add_node(connection, cluster_id, role=1)
        secondary = add_node(connection, cluster_id, host="secondary")
    for host, role in [("HOST", 2), ("different", 1)]:
        with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
            add_node(connection, cluster_id, host=host, role=role)
    with psycopg.connect(database) as connection:
        connection.execute("UPDATE hangar.node SET deleted_at=now() WHERE id=%s", (secondary,))
        replacement = add_node(connection, cluster_id, host="secondary")
        assert replacement != secondary != main


def test_observations_are_immutable_and_survive_member_retirement(database):
    with psycopg.connect(database) as connection:
        cluster_id = connection.execute(
            "INSERT INTO hangar.cluster DEFAULT VALUES RETURNING id"
        ).fetchone()[0]
        node_id = add_node(connection, cluster_id)
        observation_id = connection.execute(
            "INSERT INTO hangar.node_observation (node_id,reachability_id) "
            "VALUES (%s,2) RETURNING id",
            (node_id,),
        ).fetchone()[0]
        connection.execute("UPDATE hangar.node SET deleted_at=now() WHERE id=%s", (node_id,))
    for command in [
        "DELETE FROM hangar.node_observation WHERE id=%s",
        "UPDATE hangar.node_observation SET reachability_id=4 WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(command, (observation_id,))
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT reachability_id FROM hangar.node_observation WHERE id=%s", (observation_id,)
        ).fetchone() == (2,)


def test_probe_and_host_key_cannot_be_changed_after_verification(database):
    with psycopg.connect(database) as connection:
        cluster_id = connection.execute(
            "INSERT INTO hangar.cluster DEFAULT VALUES RETURNING id"
        ).fetchone()[0]
        key_id = connection.execute(
            "INSERT INTO hangar.ssh_host_key "
            "(cluster_id,host,port,algorithm,public_key,fingerprint) "
            "VALUES (%s,'target',22,'ssh-ed25519','public','SHA256:test') RETURNING id",
            (cluster_id,),
        ).fetchone()[0]
        probe_id = connection.execute(
            "INSERT INTO hangar.node_probe "
            "(cluster_id,actor_key,ssh_user,ssh_host,ssh_port,identity_ref,identity_host,"
            "https_base,host_key_id,target_node_id,api_major,expires_at) "
            "VALUES (%s,'commander:','owner','target',22,'managed-key','canonical-host',"
            "'https://target/api/v1',%s,%s,1,now()+interval '5 minutes') RETURNING id",
            (cluster_id, key_id, uuid4()),
        ).fetchone()[0]
    for query, record_id in [
        ("UPDATE hangar.ssh_host_key SET public_key='replacement' WHERE id=%s", key_id),
        ("UPDATE hangar.node_probe SET expires_at=now()+interval '1 hour' WHERE id=%s", probe_id),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(query, (record_id,))
