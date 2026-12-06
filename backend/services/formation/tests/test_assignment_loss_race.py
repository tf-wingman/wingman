"""Loss cannot be reported before an in-flight worker assignment finishes committing."""

import queue
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import psycopg
from hangar.agent_registry.lifecycle import record_thread_loss
from test_task_create import project, task_payload


def test_native_loss_waits_for_a_creation_that_already_read_the_live_worker(
    formation_client, project_agents, hosting_database, database
):
    client, agents = formation_client, project_agents
    project(client, agents)
    gate = int.from_bytes(uuid4().bytes[:8], signed=True)
    with psycopg.connect(database, autocommit=True) as barrier:
        barrier.execute(
            "CREATE FUNCTION formation.test_creation_gate() RETURNS trigger LANGUAGE plpgsql "
            "AS $$ BEGIN PERFORM pg_advisory_xact_lock(TG_ARGV[0]::bigint); RETURN NEW; END; $$"
        )
        barrier.execute(
            "CREATE TRIGGER test_creation_gate BEFORE INSERT ON formation.task "
            f"FOR EACH ROW EXECUTE FUNCTION formation.test_creation_gate('{gate}')"
        )
        barrier.execute("SELECT pg_advisory_lock(%s)", (gate,))
        owner = barrier.execute("SELECT pg_backend_pid()").fetchone()[0]
        with ThreadPoolExecutor(max_workers=1) as executor:
            creation = executor.submit(
                client.post,
                "/api/v1/tasks",
                json=task_payload(agents),
                headers={"Idempotency-Key": "claim"},
            )
            loss = None
            try:
                for _ in range(150):
                    waiting = barrier.execute(
                        "SELECT pid FROM pg_stat_activity WHERE datname=current_database() "
                        "AND %s=ANY(pg_blocking_pids(pid))",
                        (owner,),
                    ).fetchone()
                    if waiting:
                        break
                    assert not creation.done(), creation.result().text
                    time.sleep(0.01)
                assert waiting, "Task never reached the gate after its live-worker check"
                worker_pid = queue.Queue()

                async def lose():
                    async with hosting_database.transaction() as connection:
                        row = await (
                            await connection.execute("SELECT pg_backend_pid() AS pid")
                        ).fetchone()
                        worker_pid.put(row["pid"])
                        return await record_thread_loss(
                            connection, agents.drone, agents.settings.node_id
                        )

                loss = client.portal.start_task_soon(lose)
                source_pid = worker_pid.get(timeout=3)
                for _ in range(150):
                    blockers = barrier.execute(
                        "SELECT pg_blocking_pids(%s)", (source_pid,)
                    ).fetchone()[0]
                    if waiting[0] in blockers:
                        break
                    assert not loss.done(), "Loss committed before the concurrent assignment"
                    time.sleep(0.01)
                assert waiting[0] in blockers
                assert barrier.execute(
                    "SELECT ended_at FROM hangar.agent_instance WHERE id=%s", (agents.drone,)
                ).fetchone() == (None,)
            finally:
                barrier.execute("SELECT pg_advisory_unlock(%s)", (gate,))
            response = creation.result(timeout=5)
            assert response.status_code == 201, response.text
            assert loss is not None and loss.result(timeout=5)
        # A reporter running now will necessarily see this committed lifetime assignment.
        assert barrier.execute(
            "SELECT b.task_id,a.ended_at IS NOT NULL FROM formation.worker_binding b "
            "JOIN hangar.agent_instance a ON a.id=b.agent_id WHERE b.agent_id=%s",
            (agents.drone,),
        ).fetchone() == (UUID(response.json()["task_id"]), True)
