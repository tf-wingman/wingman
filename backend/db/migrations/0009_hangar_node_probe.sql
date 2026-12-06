-- Bind verified SSH targets to immutable public host keys and expiring probes

ALTER TABLE hangar.node ADD COLUMN identity_host text;


UPDATE hangar.node SET identity_host = ssh_host;


ALTER TABLE hangar.node ALTER COLUMN identity_host SET NOT NULL;


DROP INDEX hangar.node_active_identity_idx;


CREATE UNIQUE INDEX node_active_identity_idx
    ON hangar.node (cluster_id, ssh_user, lower(identity_host)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.ssh_host_key (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    cluster_id uuid NOT NULL REFERENCES hangar.cluster (id) ON DELETE RESTRICT,
    host text NOT NULL,
    port integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
    algorithm text NOT NULL,
    public_key text NOT NULL,
    fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (cluster_id, host, port)
);


CREATE TRIGGER ssh_host_key_immutable
    BEFORE UPDATE OR DELETE ON hangar.ssh_host_key
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.node_probe (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    cluster_id uuid NOT NULL REFERENCES hangar.cluster (id) ON DELETE RESTRICT,
    actor_key text NOT NULL,
    ssh_user text NOT NULL,
    ssh_host text NOT NULL,
    ssh_port integer NOT NULL CHECK (ssh_port BETWEEN 1 AND 65535),
    identity_ref text NOT NULL,
    identity_host text NOT NULL,
    https_base text NOT NULL,
    host_key_id uuid NOT NULL REFERENCES hangar.ssh_host_key (id) ON DELETE RESTRICT,
    target_node_id uuid NOT NULL,
    api_major integer NOT NULL CHECK (api_major > 0),
    verified_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > verified_at)
);


CREATE INDEX node_probe_expiry_idx ON hangar.node_probe (expires_at);


CREATE TRIGGER node_probe_immutable
    BEFORE UPDATE OR DELETE ON hangar.node_probe
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (8);
