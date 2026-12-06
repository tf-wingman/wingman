-- Formation reads an explicit Hangar projection and owns Project and Library records

CREATE VIEW hangar.formation_instance AS
    SELECT a.id, a.label, a.node_id, a.cluster_id, a.base_group_id, a.project_id,
        a.workspace, a.status_id, a.ended_at, n.spawning_fenced,
        n.deleted_at AS node_retired_at, b.provider_thread_ref
    FROM hangar.agent_instance a JOIN hangar.node n ON n.id = a.node_id
    LEFT JOIN hangar.thread_binding b ON b.instance_id = a.id;


INSERT INTO hangar.schema_revision (revision) VALUES (15);



-- Formation project domain

CREATE TABLE formation.project (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    workspace text NOT NULL CHECK (left(workspace, 1) = '/'),
    project_manager_id uuid NOT NULL UNIQUE
        REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    creator_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX project_directory_idx ON formation.project (created_at DESC, id);


CREATE TABLE formation.project_resource (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    project_id uuid NOT NULL REFERENCES formation.project (id) ON DELETE RESTRICT,
    kind text NOT NULL CHECK (length(btrim(kind)) BETWEEN 1 AND 80),
    label text NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 200),
    reference text NOT NULL CHECK (length(reference) > 0),
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, position)
);


CREATE TABLE formation.library (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    project_id uuid UNIQUE REFERENCES formation.project (id) ON DELETE RESTRICT,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE UNIQUE INDEX library_shared_idx ON formation.library ((true)) WHERE project_id IS NULL;


INSERT INTO formation.schema_revision (revision) VALUES (2);
