-- Cluster membership and append-only node observations

CREATE TABLE hangar.node_role (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.node_role (id, code) VALUES (1, 'main'), (2, 'secondary');


CREATE TABLE hangar.node_reachability (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.node_reachability (id, code) VALUES
    (1, 'never_seen'), (2, 'reachable'), (3, 'stale'), (4, 'offline');


CREATE TABLE hangar.cluster (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    membership_revision bigint NOT NULL DEFAULT 1 CHECK (membership_revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.node (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    cluster_id uuid NOT NULL REFERENCES hangar.cluster (id) ON DELETE RESTRICT,
    ssh_user text NOT NULL CHECK (length(ssh_user) > 0),
    ssh_host text NOT NULL CHECK (length(ssh_host) > 0),
    ssh_port integer NOT NULL DEFAULT 22 CHECK (ssh_port BETWEEN 1 AND 65535),
    role_id smallint NOT NULL REFERENCES hangar.node_role (id) ON DELETE RESTRICT,
    https_base text NOT NULL,
    fingerprint text,
    spawning_fenced boolean NOT NULL DEFAULT false,
    removal_operation_id uuid,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);


CREATE UNIQUE INDEX node_active_identity_idx
    ON hangar.node (cluster_id, ssh_user, lower(ssh_host)) WHERE deleted_at IS NULL;


CREATE UNIQUE INDEX node_main_idx
    ON hangar.node (cluster_id) WHERE role_id = 1 AND deleted_at IS NULL;


CREATE INDEX node_cluster_role_idx ON hangar.node (cluster_id, role_id, deleted_at);


CREATE TABLE hangar.node_observation (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    reachability_id smallint NOT NULL
        REFERENCES hangar.node_reachability (id) ON DELETE RESTRICT,
    observed_at timestamptz NOT NULL DEFAULT now(),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX node_observation_latest_idx
    ON hangar.node_observation (node_id, observed_at DESC, id DESC);


CREATE TRIGGER node_observation_immutable
    BEFORE UPDATE OR DELETE ON hangar.node_observation
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (7);
