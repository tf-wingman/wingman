-- Project creation and the first manager request use the same key under separate operations.

CREATE VIEW formation.coding_project_launch AS
    SELECT created.actor_key, created.idempotency_key, project.id AS project_id,
        created.response_body->>'name' AS name, request.id AS request_id,
        CASE WHEN request.id IS NOT NULL THEN
            COALESCE(outcome.state, CASE WHEN manager.ended_at IS NOT NULL
                OR manager.node_retired_at IS NOT NULL THEN 'unavailable' ELSE 'queued' END)
        END AS delegation_state,
        outcome.error_code AS delegation_error
    FROM formation.operation_receipt created
    JOIN formation.project project ON project.id = (created.response_body->>'id')::uuid
    LEFT JOIN formation.operation_receipt delegated
        ON delegated.actor_key = created.actor_key
        AND delegated.idempotency_key = created.idempotency_key
        AND delegated.operation = 'project_request' AND delegated.response_status = 202
    LEFT JOIN formation.project_request request
        ON request.id = (delegated.response_body->>'request_id')::uuid
        AND request.project_id = project.id
    LEFT JOIN hangar.formation_instance manager ON manager.id = request.manager_id
    LEFT JOIN hangar.project_request_turn outcome
        ON outcome.request_id = request.id AND outcome.instance_id = request.manager_id
    WHERE created.operation = 'create_project' AND created.response_status = 201
        AND created.idempotency_key LIKE 'coding:%';


INSERT INTO formation.schema_revision (revision) VALUES (22);


INSERT INTO hangar.schema_revision (revision) VALUES (31);
