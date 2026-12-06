-- Read projections cross service boundaries without granting data ownership

CREATE VIEW hangar.formation_node AS
    SELECT id, cluster_id, ssh_user, identity_host, https_base, role_id,
        spawning_fenced, deleted_at
    FROM hangar.node;


CREATE VIEW formation.worker_assignment AS
    SELECT b.agent_id, b.task_id, b.node_id, r.code AS role, t.status_id,
        t.active_dispatch_id
    FROM formation.worker_binding b JOIN formation.task_role a
        ON a.task_id = b.task_id AND a.worker_binding_id = b.id
    JOIN formation.worker_role r ON r.id = a.role_id
    JOIN formation.task t ON t.id = b.task_id;


INSERT INTO hangar.schema_revision (revision) VALUES (16);


INSERT INTO formation.schema_revision (revision) VALUES (4);
