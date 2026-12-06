-- Hangar validates updates and observes their Formation acknowledgements through a read projection

CREATE VIEW formation.worker_dispatch AS
    SELECT d.id, d.task_id, d.agent_id, d.node_id, d.state_id, d.operation,
        d.target_start_dispatch_id, d.body, t.status_id AS task_status_id, t.active_dispatch_id
    FROM formation.dispatch d JOIN formation.task t ON t.id = d.task_id;


INSERT INTO formation.schema_revision (revision) VALUES (14);
