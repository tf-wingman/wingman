-- Hangar observes Formation's durable confirmation without writing its stop record

CREATE OR REPLACE VIEW formation.worker_stop AS
    SELECT id, task_id, agent_id, node_id, body, state_id
    FROM formation.task_stop WHERE body IS NOT NULL;


INSERT INTO formation.schema_revision (revision) VALUES (12);
