-- Agent responsibilities and definition provenance

CREATE TABLE hangar.base_group (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE,
    cardinality text NOT NULL CHECK (cardinality IN ('cluster', 'node', 'project', 'many')),
    worker_eligible boolean NOT NULL
);


INSERT INTO hangar.base_group (id, code, cardinality, worker_eligible) VALUES
    (1, 'wingman', 'cluster', false),
    (2, 'coordinator', 'node', false),
    (3, 'project_manager', 'project', false),
    (4, 'drone', 'many', true);


CREATE TABLE hangar.definition_origin (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.definition_origin (id, code) VALUES
    (1, 'built_in'),
    (2, 'custom');


CREATE TABLE hangar.coding_tool (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.coding_tool (id, code) VALUES
    (1, 'opencode'),
    (2, 'codex'),
    (3, 'claude_code');


INSERT INTO hangar.schema_revision (revision) VALUES (2);
