-- Current schema and seeds. Released upgrades live in migrations/.
-- Cyclic foreign keys are declared after both referenced tables exist.

-- hangar service infrastructure

CREATE SCHEMA hangar;


CREATE TABLE hangar.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO hangar.schema_revision (revision) VALUES (1);


CREATE TABLE hangar.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES hangar.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE hangar.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES hangar.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE hangar.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE hangar.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON hangar.read_snapshot (expires_at);



-- formation service infrastructure

CREATE SCHEMA formation;


CREATE TABLE formation.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO formation.schema_revision (revision) VALUES (1);


CREATE TABLE formation.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE formation.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES formation.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE formation.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES formation.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE formation.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE formation.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON formation.read_snapshot (expires_at);



-- file_store service infrastructure

CREATE SCHEMA file_store;


CREATE TABLE file_store.schema_revision (
    revision integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);


INSERT INTO file_store.schema_revision (revision) VALUES (1);


CREATE TABLE file_store.config_target (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE file_store.config_setting (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES file_store.config_target (id) ON DELETE CASCADE,
    key text NOT NULL,
    effective jsonb NOT NULL,
    desired jsonb NOT NULL,
    pending_restart boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, key)
);


CREATE TABLE file_store.config_change (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    target_id uuid NOT NULL REFERENCES file_store.config_target (id) ON DELETE RESTRICT,
    revision bigint NOT NULL,
    actor jsonb NOT NULL,
    changes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, revision)
);


CREATE TABLE file_store.operation_receipt (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    actor_key text NOT NULL,
    operation text NOT NULL,
    idempotency_key text NOT NULL,
    fingerprint text NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (actor_key, operation, idempotency_key),
    CHECK ((response_status IS NULL) = (response_body IS NULL))
);


CREATE TABLE file_store.read_snapshot (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    query_hash text NOT NULL,
    as_of timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    rows jsonb NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (expires_at > as_of)
);


CREATE INDEX read_snapshot_expiry_idx ON file_store.read_snapshot (expires_at);



-- Immutable originals and attachment-name projection

CREATE TABLE file_store.availability (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO file_store.availability (id, code) VALUES
    (1, 'available'),
    (2, 'unavailable');


CREATE TABLE file_store.stored_file (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    hash text NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{64}$'),
    algorithm text NOT NULL DEFAULT 'sha256' CHECK (algorithm = 'sha256'),
    bytes bigint NOT NULL CHECK (bytes >= 0),
    media_type text NOT NULL,
    backend_locator text NOT NULL,
    availability_id smallint NOT NULL REFERENCES file_store.availability (id) ON DELETE RESTRICT,
    first_stored_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX stored_file_time_idx ON file_store.stored_file (first_stored_at, hash);


CREATE INDEX stored_file_size_idx ON file_store.stored_file (bytes, hash);


CREATE TABLE file_store.attachment_alias (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    stored_file_id uuid NOT NULL REFERENCES file_store.stored_file (id) ON DELETE RESTRICT,
    source_owner text NOT NULL CHECK (source_owner IN ('hangar', 'formation')),
    source_reference_id uuid NOT NULL,
    filename text NOT NULL CHECK (length(filename) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_owner, source_reference_id)
);


CREATE INDEX attachment_alias_file_idx
    ON file_store.attachment_alias (stored_file_id, filename);


CREATE INDEX attachment_alias_name_idx ON file_store.attachment_alias (lower(filename));


INSERT INTO file_store.schema_revision (revision) VALUES (2);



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
    (3, 'claude_code'),
    (4, 'antigravity');


INSERT INTO hangar.schema_revision (revision) VALUES (2);



-- Versioned agent templates

CREATE TABLE hangar.agent_template (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    code text NOT NULL UNIQUE,
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    origin_id smallint NOT NULL REFERENCES hangar.definition_origin (id) ON DELETE RESTRICT,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);


CREATE UNIQUE INDEX agent_template_active_name_idx
    ON hangar.agent_template (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.agent_template_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    instructions text NOT NULL CHECK (length(btrim(instructions)) > 0),
    default_model text NOT NULL,
    default_effort text NOT NULL,
    skill_setup jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(skill_setup) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    recommended_harness_id uuid,
    UNIQUE (template_id, revision),
    UNIQUE (template_id, revision, name)
);


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.agent_template
    ADD CONSTRAINT agent_template_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.agent_template_revision (template_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


CREATE TABLE hangar.template_in_base_group (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_revision_id uuid NOT NULL
        REFERENCES hangar.agent_template_revision (id) ON DELETE RESTRICT,
    base_group_id smallint NOT NULL REFERENCES hangar.base_group (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (template_revision_id, base_group_id)
);


CREATE INDEX template_in_base_group_group_idx
    ON hangar.template_in_base_group (base_group_id, template_revision_id);


CREATE FUNCTION hangar.reject_immutable_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Immutable Hangar history cannot be changed' USING ERRCODE = '23514';
END;
$$;


CREATE TRIGGER agent_template_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.agent_template_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_base_group_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_base_group
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (3);



-- Versioned group definitions

CREATE TABLE hangar.agent_group (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    origin_id smallint NOT NULL REFERENCES hangar.definition_origin (id) ON DELETE RESTRICT,
    source_id uuid,
    source_revision bigint,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((source_id IS NULL) = (source_revision IS NULL)),
    CHECK (source_id IS DISTINCT FROM id)
);


CREATE UNIQUE INDEX agent_group_active_name_idx
    ON hangar.agent_group (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.agent_group_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    group_id uuid NOT NULL REFERENCES hangar.agent_group (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    description text NOT NULL,
    base_group_id smallint NOT NULL REFERENCES hangar.base_group (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_id, revision),
    UNIQUE (group_id, revision, name),
    CONSTRAINT agent_group_revision_id_base_unique UNIQUE (id, base_group_id)
);


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.agent_group
    ADD CONSTRAINT agent_group_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.agent_group_revision (group_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.agent_group
    ADD CONSTRAINT agent_group_source_revision_fk
    FOREIGN KEY (source_id, source_revision)
    REFERENCES hangar.agent_group_revision (group_id, revision) ON DELETE RESTRICT;


CREATE TABLE hangar.template_in_group_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    group_revision_id uuid NOT NULL REFERENCES hangar.agent_group_revision (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_revision_id, template_id)
);


CREATE INDEX template_in_group_revision_template_idx
    ON hangar.template_in_group_revision (template_id, group_revision_id);


CREATE TRIGGER agent_group_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.agent_group_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_group_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_group_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (4);



-- Versioned executable harness profiles

CREATE TABLE hangar.harness_profile (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    origin_id smallint NOT NULL REFERENCES hangar.definition_origin (id) ON DELETE RESTRICT,
    source_id uuid,
    source_revision bigint,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((source_id IS NULL) = (source_revision IS NULL)),
    CHECK (source_id IS DISTINCT FROM id)
);


CREATE UNIQUE INDEX harness_profile_active_name_idx
    ON hangar.harness_profile (lower(name)) WHERE deleted_at IS NULL;


CREATE TABLE hangar.harness_profile_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    harness_id uuid NOT NULL REFERENCES hangar.harness_profile (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    name text NOT NULL,
    description text NOT NULL,
    connector_id smallint NOT NULL REFERENCES hangar.coding_tool (id) ON DELETE RESTRICT,
    instructions text NOT NULL,
    default_model text NOT NULL,
    default_effort text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (harness_id, revision),
    UNIQUE (harness_id, revision, name)
);


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.harness_profile
    ADD CONSTRAINT harness_profile_current_revision_fk
    FOREIGN KEY (id, revision, name)
    REFERENCES hangar.harness_profile_revision (harness_id, revision, name)
    DEFERRABLE INITIALLY DEFERRED;


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.harness_profile
    ADD CONSTRAINT harness_profile_source_revision_fk
    FOREIGN KEY (source_id, source_revision)
    REFERENCES hangar.harness_profile_revision (harness_id, revision) ON DELETE RESTRICT;


CREATE TABLE hangar.template_in_harness_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    template_id uuid NOT NULL REFERENCES hangar.agent_template (id) ON DELETE RESTRICT,
    harness_revision_id uuid NOT NULL
        REFERENCES hangar.harness_profile_revision (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (harness_revision_id, template_id)
);


CREATE INDEX template_in_harness_revision_template_idx
    ON hangar.template_in_harness_revision (template_id, harness_revision_id);


CREATE TRIGGER harness_profile_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.harness_profile_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TRIGGER template_in_harness_revision_immutable
    BEFORE UPDATE OR DELETE ON hangar.template_in_harness_revision
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (5);


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.agent_template_revision
    ADD CONSTRAINT agent_template_revision_recommended_harness_id_fkey
    FOREIGN KEY (recommended_harness_id) REFERENCES hangar.harness_profile (id) ON DELETE RESTRICT;


INSERT INTO hangar.schema_revision (revision) VALUES (6);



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
    deleted_at timestamptz,
    identity_host text NOT NULL,
    CONSTRAINT node_id_cluster_unique UNIQUE (id, cluster_id)
);


CREATE UNIQUE INDEX node_active_identity_idx
    ON hangar.node (cluster_id, ssh_user, lower(identity_host)) WHERE deleted_at IS NULL;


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



-- Verified SSH targets and expiring admission probes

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



-- Hosted instances bind immutable catalog revisions and singleton responsibility

CREATE TABLE hangar.instance_status (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.instance_status (id, code) VALUES
    (1, 'provisioning'), (2, 'idle'), (3, 'running'),
    (4, 'paused'), (5, 'uncertain'), (6, 'ended');


CREATE TABLE hangar.agent_instance (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    cluster_id uuid NOT NULL REFERENCES hangar.cluster (id) ON DELETE RESTRICT,
    node_id uuid NOT NULL,
    label text NOT NULL CHECK (length(label) BETWEEN 1 AND 200),
    group_revision_id uuid NOT NULL,
    template_revision_id uuid NOT NULL
        REFERENCES hangar.agent_template_revision (id) ON DELETE RESTRICT,
    harness_revision_id uuid NOT NULL
        REFERENCES hangar.harness_profile_revision (id) ON DELETE RESTRICT,
    base_group_id smallint NOT NULL REFERENCES hangar.base_group (id) ON DELETE RESTRICT,
    project_id uuid,
    workspace text NOT NULL CHECK (length(workspace) > 0),
    model text NOT NULL CHECK (length(model) > 0),
    effort text NOT NULL CHECK (length(effort) > 0),
    status_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.instance_status (id) ON DELETE RESTRICT,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    observed_at timestamptz,
    ended_at timestamptz,
    end_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, node_id),
    FOREIGN KEY (node_id, cluster_id) REFERENCES hangar.node (id, cluster_id) ON DELETE RESTRICT,
    FOREIGN KEY (group_revision_id, base_group_id)
        REFERENCES hangar.agent_group_revision (id, base_group_id) ON DELETE RESTRICT,
    CHECK (base_group_id <> 3 OR project_id IS NOT NULL),
    CHECK (base_group_id NOT IN (1, 2) OR project_id IS NULL),
    CHECK ((status_id = 6) = (ended_at IS NOT NULL)),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);


CREATE UNIQUE INDEX agent_instance_wingman_idx
    ON hangar.agent_instance (cluster_id) WHERE base_group_id = 1 AND ended_at IS NULL;


CREATE UNIQUE INDEX agent_instance_coordinator_idx
    ON hangar.agent_instance (node_id) WHERE base_group_id = 2 AND ended_at IS NULL;


CREATE UNIQUE INDEX agent_instance_project_manager_idx
    ON hangar.agent_instance (project_id) WHERE base_group_id = 3 AND ended_at IS NULL;


CREATE INDEX agent_instance_directory_idx
    ON hangar.agent_instance (cluster_id, node_id, status_id, created_at, id);


CREATE INDEX agent_instance_group_idx ON hangar.agent_instance (group_revision_id);


CREATE INDEX agent_instance_template_idx ON hangar.agent_instance (template_revision_id);


CREATE INDEX agent_instance_harness_idx ON hangar.agent_instance (harness_revision_id);


CREATE FUNCTION hangar.preserve_instance_binding() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.cluster_id, NEW.node_id, NEW.group_revision_id, NEW.template_revision_id,
           NEW.harness_revision_id, NEW.base_group_id, NEW.project_id, NEW.workspace, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.cluster_id, OLD.node_id, OLD.group_revision_id, OLD.template_revision_id,
           OLD.harness_revision_id, OLD.base_group_id, OLD.project_id, OLD.workspace, OLD.created_at)
       OR (OLD.ended_at IS NOT NULL AND ROW(NEW.status_id, NEW.ended_at, NEW.end_reason)
           IS DISTINCT FROM ROW(OLD.status_id, OLD.ended_at, OLD.end_reason)) THEN
        RAISE EXCEPTION 'Instance binding and ended identity are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER agent_instance_binding_immutable
    BEFORE UPDATE ON hangar.agent_instance
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_instance_binding();


CREATE TRIGGER agent_instance_no_delete
    BEFORE DELETE ON hangar.agent_instance
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (9);



-- One permanent provider thread per instance, including ended history

CREATE TABLE hangar.thread_binding (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE,
    node_id uuid NOT NULL,
    connector_id smallint NOT NULL REFERENCES hangar.coding_tool (id) ON DELETE RESTRICT,
    provider_thread_ref text NOT NULL CHECK (length(provider_thread_ref) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (node_id, connector_id, provider_thread_ref),
    FOREIGN KEY (instance_id, node_id)
        REFERENCES hangar.agent_instance (id, node_id) ON DELETE RESTRICT
);


CREATE TRIGGER thread_binding_immutable
    BEFORE UPDATE OR DELETE ON hangar.thread_binding
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.connector_observation (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    connector_id smallint NOT NULL REFERENCES hangar.coding_tool (id) ON DELETE RESTRICT,
    supported_settings jsonb NOT NULL CHECK (jsonb_typeof(supported_settings) = 'array'),
    capabilities jsonb NOT NULL CHECK (jsonb_typeof(capabilities) = 'object'),
    observed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX connector_observation_latest_idx
    ON hangar.connector_observation (node_id, connector_id, observed_at DESC, id DESC);


CREATE TRIGGER connector_observation_immutable
    BEFORE UPDATE OR DELETE ON hangar.connector_observation
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (10);



-- Lifetime Conversation records preserve exact prepared inputs and turn outcomes

CREATE TABLE hangar.conversation_entry_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.conversation_entry_kind (id, code) VALUES
    (1, 'input'), (2, 'result'), (3, 'question'), (4, 'answer'),
    (5, 'timeout'), (6, 'safety_error'), (7, 'error');


CREATE TABLE hangar.conversation_actor_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.conversation_actor_kind (id, code) VALUES
    (1, 'commander'), (2, 'agent'), (3, 'system');


CREATE TABLE hangar.conversation (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    latest_sequence bigint NOT NULL DEFAULT 0 CHECK (latest_sequence >= 0),
    latest_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((latest_sequence = 0) = (latest_at IS NULL))
);


CREATE INDEX conversation_latest_idx ON hangar.conversation (latest_at DESC NULLS LAST, id);


CREATE TABLE hangar.conversation_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_id uuid NOT NULL REFERENCES hangar.conversation (id) ON DELETE RESTRICT,
    sequence bigint NOT NULL CHECK (sequence > 0),
    kind_id smallint NOT NULL REFERENCES hangar.conversation_entry_kind (id) ON DELETE RESTRICT,
    actor_kind_id smallint NOT NULL REFERENCES hangar.conversation_actor_kind (id) ON DELETE RESTRICT,
    actor_agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    text text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    source_message_id uuid,
    dispatch_id uuid,
    task_id uuid,
    source_task_entry_id uuid,
    provider_turn_ref text,
    search_text tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, sequence),
    CHECK ((actor_kind_id = 2) = (actor_agent_id IS NOT NULL)),
    CHECK (source_task_entry_id IS NULL OR task_id IS NOT NULL)
);


CREATE INDEX conversation_entry_task_idx ON hangar.conversation_entry (task_id, conversation_id, sequence);


CREATE INDEX conversation_entry_kind_time_idx ON hangar.conversation_entry (kind_id, at, conversation_id);


CREATE INDEX conversation_entry_search_idx ON hangar.conversation_entry USING gin (search_text);


CREATE UNIQUE INDEX conversation_entry_dispatch_input_idx
    ON hangar.conversation_entry (dispatch_id) WHERE kind_id = 1 AND dispatch_id IS NOT NULL;


CREATE TRIGGER conversation_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.conversation_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.file_in_conversation_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_entry_id, position)
);


CREATE INDEX file_in_conversation_entry_hash_idx ON hangar.file_in_conversation_entry (hash);


CREATE TRIGGER file_in_conversation_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.file_in_conversation_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.conversation_entry_in_task_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL UNIQUE
        REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    task_id uuid NOT NULL,
    task_entry_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX conversation_entry_in_task_entry_task_idx
    ON hangar.conversation_entry_in_task_entry (task_id, task_entry_id);


CREATE TRIGGER conversation_entry_in_task_entry_immutable
    BEFORE UPDATE OR DELETE ON hangar.conversation_entry_in_task_entry
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (11);



-- Durable creation attempts distinguish an unsent reservation from an ambiguous provider effect

CREATE TABLE hangar.instance_creation (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    operation_receipt_id uuid NOT NULL UNIQUE
        REFERENCES hangar.operation_receipt (id) ON DELETE RESTRICT,
    attempted_at timestamptz,
    confirmed_at timestamptz,
    failure_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (confirmed_at IS NULL OR attempted_at IS NOT NULL)
);


CREATE FUNCTION hangar.preserve_creation_attempt() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.instance_id, NEW.operation_receipt_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.instance_id, OLD.operation_receipt_id, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at) THEN
        RAISE EXCEPTION 'Provider creation identity and recorded attempts are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER instance_creation_attempt_immutable
    BEFORE UPDATE ON hangar.instance_creation
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_creation_attempt();


CREATE TRIGGER instance_creation_no_delete
    BEFORE DELETE ON hangar.instance_creation
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (12);



-- Confirmed native thread loss remains reportable until Formation acknowledges it

CREATE TABLE hangar.thread_loss (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    thread_binding_id uuid NOT NULL UNIQUE
        REFERENCES hangar.thread_binding (id) ON DELETE RESTRICT,
    observed_at timestamptz NOT NULL DEFAULT now(),
    reason text NOT NULL,
    reported_at timestamptz,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((reported_at IS NULL) = (response_body IS NULL))
);


CREATE INDEX thread_loss_pending_idx ON hangar.thread_loss (created_at, id) WHERE reported_at IS NULL;


CREATE FUNCTION hangar.preserve_thread_loss() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.thread_binding_id, NEW.observed_at, NEW.reason, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.thread_binding_id, OLD.observed_at, OLD.reason, OLD.created_at)
       OR (OLD.reported_at IS NOT NULL AND ROW(NEW.reported_at, NEW.response_body)
           IS DISTINCT FROM ROW(OLD.reported_at, OLD.response_body)) THEN
        RAISE EXCEPTION 'Thread loss evidence and accepted report are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER thread_loss_evidence_immutable
    BEFORE UPDATE ON hangar.thread_loss
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_thread_loss();


CREATE TRIGGER thread_loss_no_delete
    BEFORE DELETE ON hangar.thread_loss
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (13);



-- Native thread turns keep prompt identity, execution evidence and provider-reported usage

CREATE TABLE hangar.turn_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.turn_state (id, code) VALUES
    (1, 'pending'), (2, 'running'), (3, 'completed'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.thread_turn (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    request_id uuid NOT NULL UNIQUE,
    request_fingerprint text NOT NULL,
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    input_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    output_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.turn_state (id) ON DELETE RESTRICT,
    model text NOT NULL,
    effort text NOT NULL,
    attempted_at timestamptz,
    started_at timestamptz,
    completed_at timestamptz,
    provider_turn_ref text,
    stop_reason text,
    usage jsonb CHECK (usage IS NULL OR jsonb_typeof(usage) = 'object'),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    work jsonb CHECK (work IS NULL OR (jsonb_typeof(work) = 'object' AND octet_length(work::text) <= 6291456)),
    CHECK (started_at IS NULL OR attempted_at IS NOT NULL),
    CHECK (state_id <> 2 OR started_at IS NOT NULL),
    CHECK (state_id <> 3 OR (completed_at IS NOT NULL AND output_entry_id IS NOT NULL))
);


CREATE UNIQUE INDEX thread_turn_active_idx
    ON hangar.thread_turn (instance_id) WHERE state_id IN (1, 2, 4);


CREATE INDEX thread_turn_instance_time_idx
    ON hangar.thread_turn (instance_id, completed_at DESC, id);


CREATE INDEX thread_turn_usage_time_idx ON hangar.thread_turn (completed_at, instance_id);


CREATE FUNCTION hangar.preserve_turn_input() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.request_id, NEW.request_fingerprint, NEW.instance_id, NEW.input_entry_id, NEW.model, NEW.effort, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.request_id, OLD.request_fingerprint, OLD.instance_id, OLD.input_entry_id, OLD.model, OLD.effort, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.started_at IS NOT NULL AND NEW.started_at IS DISTINCT FROM OLD.started_at)
       OR (OLD.state_id IN (3, 5) AND ROW(NEW.state_id, NEW.output_entry_id, NEW.completed_at,
                NEW.provider_turn_ref, NEW.stop_reason, NEW.usage, NEW.error_code, NEW.work)
           IS DISTINCT FROM ROW(OLD.state_id, OLD.output_entry_id, OLD.completed_at,
                OLD.provider_turn_ref, OLD.stop_reason, OLD.usage, OLD.error_code, OLD.work)) THEN
        RAISE EXCEPTION 'Turn identity, execution evidence and final outcome are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER thread_turn_input_immutable
    BEFORE UPDATE ON hangar.thread_turn
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_turn_input();


CREATE TRIGGER thread_turn_no_delete
    BEFORE DELETE ON hangar.thread_turn
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (14);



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



-- Formation Task history, permanent worker assignments and durable outgoing dispatch

CREATE TABLE formation.task_status (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.task_status (id, code) VALUES
    (1, 'created'), (2, 'in_progress'), (3, 'submitted'), (4, 'testing'),
    (5, 'findings_submitted'), (6, 'fixing'), (7, 'fix_submitted'), (8, 'paused'),
    (9, 'done'), (10, 'failed'), (11, 'blocked'), (12, 'stopped_by_user'), (13, 'cancelled');


CREATE TABLE formation.worker_role (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.worker_role (id, code) VALUES (1, 'assignee'), (2, 'tester'), (3, 'fixer');


CREATE TABLE formation.actor_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.actor_kind (id, code) VALUES (1, 'commander'), (2, 'agent'), (3, 'system');


CREATE TABLE formation.task_entry_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.task_entry_kind (id, code) VALUES
    (1, 'created'), (2, 'started'), (3, 'submitted'), (4, 'findings_submitted'),
    (5, 'fix_submitted'), (6, 'done'), (7, 'failed'), (8, 'paused'),
    (9, 'provider_safety_stop'), (10, 'execution_error'), (11, 'comment'),
    (12, 'question'), (13, 'answer'), (14, 'progress'), (15, 'correction'),
    (16, 'scope_amendment'), (17, 'stopped'), (18, 'resumed'), (19, 'cancelled');


CREATE TABLE formation.dispatch_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.dispatch_state (id, code) VALUES
    (1, 'pending'), (2, 'accepted'), (3, 'started'), (4, 'delivered'),
    (5, 'uncertain'), (6, 'rejected'), (7, 'suppressed');


CREATE TABLE formation.task (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    project_id uuid NOT NULL REFERENCES formation.project (id) ON DELETE RESTRICT,
    creator_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    testing_required boolean NOT NULL DEFAULT false,
    original_payload jsonb NOT NULL CHECK (jsonb_typeof(original_payload) = 'object'),
    effective_payload jsonb NOT NULL CHECK (jsonb_typeof(effective_payload) = 'object'),
    status_id smallint NOT NULL DEFAULT 1 REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    latest_sequence bigint NOT NULL DEFAULT 0 CHECK (latest_sequence >= 0),
    active_dispatch_id uuid,
    first_done_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    frozen_scope_entry_id uuid,
    frozen_scope jsonb CHECK (frozen_scope IS NULL OR jsonb_typeof(frozen_scope) = 'object'),
    current_submission_id uuid,
    current_findings_id uuid,
    current_fix_id uuid,
    CONSTRAINT task_frozen_scope_pair CHECK ((frozen_scope_entry_id IS NULL) = (frozen_scope IS NULL)),
    paused_status_id smallint REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    pause_entry_id uuid,
    CONSTRAINT task_pause_pair CHECK ((paused_status_id IS NULL) = (pause_entry_id IS NULL)),
    CONSTRAINT task_pause_phase CHECK (paused_status_id IS NULL OR paused_status_id IN (2, 4, 6)),
    CONSTRAINT task_paused_has_reason CHECK (status_id <> 8 OR pause_entry_id IS NOT NULL),
    current_stop_id uuid,
    CONSTRAINT task_stopped_has_request CHECK (status_id <> 12 OR current_stop_id IS NOT NULL)
);


CREATE INDEX task_board_idx ON formation.task (project_id, status_id, updated_at DESC, id);


CREATE INDEX task_done_idx ON formation.task (first_done_at) WHERE first_done_at IS NOT NULL;


CREATE TABLE formation.worker_binding (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    agent_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    agent_label text NOT NULL,
    node_label text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, id)
);


CREATE INDEX worker_binding_task_idx ON formation.worker_binding (task_id);


CREATE TABLE formation.task_role (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    role_id smallint NOT NULL REFERENCES formation.worker_role (id) ON DELETE RESTRICT,
    worker_binding_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, role_id),
    FOREIGN KEY (task_id, worker_binding_id)
        REFERENCES formation.worker_binding (task_id, id) ON DELETE RESTRICT
);


CREATE TABLE formation.task_entry (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    sequence bigint NOT NULL CHECK (sequence > 0),
    kind_id smallint NOT NULL REFERENCES formation.task_entry_kind (id) ON DELETE RESTRICT,
    actor_kind_id smallint NOT NULL REFERENCES formation.actor_kind (id) ON DELETE RESTRICT,
    actor_agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    role_id smallint REFERENCES formation.worker_role (id) ON DELETE RESTRICT,
    from_status_id smallint REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    to_status_id smallint NOT NULL REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    start_dispatch_id uuid,
    conversation_id uuid,
    conversation_entry_id uuid,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    links jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(links) = 'object'),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (task_id, sequence),
    UNIQUE (task_id, id),
    CHECK ((actor_kind_id = 2) = (actor_agent_id IS NOT NULL)),
    CHECK ((conversation_id IS NULL) = (conversation_entry_id IS NULL)),
    amendment jsonb CHECK (amendment IS NULL OR jsonb_typeof(amendment) = 'object'),
    CONSTRAINT task_entry_amendment_kind CHECK ((kind_id = 16) = (amendment IS NOT NULL))
);


CREATE TABLE formation.task_attachment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_entry_id uuid NOT NULL REFERENCES formation.task_entry (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    position integer NOT NULL CHECK (position >= 0),
    UNIQUE (task_entry_id, position)
);


CREATE TABLE formation.dispatch (
    id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    agent_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    role_id smallint NOT NULL REFERENCES formation.worker_role (id) ON DELETE RESTRICT,
    source_entry_id uuid NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1 REFERENCES formation.dispatch_state (id) ON DELETE RESTRICT,
    accepted_at timestamptz,
    started_at timestamptz,
    conversation_entry_id uuid,
    provider_turn_ref text,
    reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, id),
    FOREIGN KEY (task_id, source_entry_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    first_sent_at timestamptz,
    last_sent_at timestamptz,
    operation text GENERATED ALWAYS AS (body->>'operation') STORED NOT NULL,
    target_start_dispatch_id uuid GENERATED ALWAYS AS (
        CASE WHEN body->>'operation' = 'update' THEN (body->>'target_start_dispatch_id')::uuid END
    ) STORED,
    CONSTRAINT dispatch_operation CHECK (operation IN ('start', 'update', 'resume')),
    CONSTRAINT dispatch_update_target CHECK ((operation = 'update') = (target_start_dispatch_id IS NOT NULL)),
    CONSTRAINT dispatch_update_same_task FOREIGN KEY (task_id, target_start_dispatch_id)
        REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT
);


CREATE INDEX dispatch_backlog_idx ON formation.dispatch (node_id, created_at, id)
    WHERE state_id IN (1, 2, 5);


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.task
    ADD CONSTRAINT task_active_dispatch_fk
    FOREIGN KEY (id, active_dispatch_id) REFERENCES formation.dispatch (task_id, id)
    DEFERRABLE INITIALLY DEFERRED;


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.task_entry
    ADD CONSTRAINT task_entry_start_dispatch_fk
    FOREIGN KEY (task_id, start_dispatch_id) REFERENCES formation.dispatch (task_id, id)
    DEFERRABLE INITIALLY DEFERRED;


CREATE FUNCTION formation.reject_immutable_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Accepted Task history and assignments are immutable' USING ERRCODE = '23514';
END;
$$;


CREATE TRIGGER worker_binding_immutable BEFORE UPDATE OR DELETE ON formation.worker_binding
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE TRIGGER task_role_immutable BEFORE UPDATE OR DELETE ON formation.task_role
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE TRIGGER task_entry_immutable BEFORE UPDATE OR DELETE ON formation.task_entry
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE TRIGGER task_attachment_immutable BEFORE UPDATE OR DELETE ON formation.task_attachment
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE FUNCTION formation.require_task_roles() RETURNS trigger
    LANGUAGE plpgsql AS $$
DECLARE
    target uuid;
    assignees integer;
    testers integer;
    fixers integer;
    required_count integer;
BEGIN
    IF TG_TABLE_NAME = 'task' THEN
        target := NEW.id;
    ELSE
        target := NEW.task_id;
    END IF;
    SELECT count(*) FILTER (WHERE role_id = 1), count(*) FILTER (WHERE role_id = 2),
        count(*) FILTER (WHERE role_id = 3) INTO assignees, testers, fixers
        FROM formation.task_role WHERE task_id = target;
    SELECT CASE WHEN testing_required THEN 1 ELSE 0 END INTO required_count
        FROM formation.task WHERE id = target;
    IF assignees <> 1 OR testers <> required_count OR fixers <> required_count THEN
        RAISE EXCEPTION 'A Task requires one Assignee and paired optional Tester and Fixer'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;


CREATE CONSTRAINT TRIGGER task_roles_required AFTER INSERT ON formation.task
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION formation.require_task_roles();


CREATE CONSTRAINT TRIGGER task_roles_paired AFTER INSERT ON formation.task_role
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION formation.require_task_roles();


CREATE FUNCTION formation.preserve_task_identity() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.project_id, NEW.creator_id, NEW.testing_required, NEW.original_payload, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.project_id, OLD.creator_id, OLD.testing_required, OLD.original_payload, OLD.created_at)
       OR (OLD.status_id IN (9, 10, 11, 13) AND NEW.status_id <> OLD.status_id)
       OR (OLD.frozen_scope_entry_id IS NOT NULL AND
            ROW(NEW.frozen_scope_entry_id, NEW.frozen_scope, NEW.effective_payload)
            IS DISTINCT FROM ROW(OLD.frozen_scope_entry_id, OLD.frozen_scope, OLD.effective_payload)) THEN
        RAISE EXCEPTION 'Task identity, frozen requirements and terminal status are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_identity_immutable BEFORE UPDATE ON formation.task
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_identity();


CREATE TRIGGER task_no_delete BEFORE DELETE ON formation.task
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE FUNCTION formation.preserve_dispatch_body() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.agent_id, NEW.node_id, NEW.role_id, NEW.source_entry_id, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.agent_id, OLD.node_id, OLD.role_id, OLD.source_entry_id, OLD.body, OLD.created_at) THEN
        RAISE EXCEPTION 'Dispatch identity and request are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER dispatch_body_immutable BEFORE UPDATE ON formation.dispatch
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_dispatch_body();


CREATE TRIGGER dispatch_no_delete BEFORE DELETE ON formation.dispatch
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (3);



-- Read projections cross service boundaries without granting data ownership

CREATE VIEW hangar.formation_node AS
    SELECT id, cluster_id, ssh_user, identity_host, https_base, role_id,
        spawning_fenced, deleted_at
    FROM hangar.node;


INSERT INTO hangar.schema_revision (revision) VALUES (16);


INSERT INTO formation.schema_revision (revision) VALUES (4);



-- Related work is a metadata link, not a scheduling dependency

CREATE TABLE formation.related_task_in_task (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    related_task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, related_task_id),
    UNIQUE (task_id, position),
    CHECK (task_id <> related_task_id)
);


CREATE TRIGGER related_task_in_task_immutable BEFORE UPDATE OR DELETE ON formation.related_task_in_task
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (5);



-- One current connection generation per node, with atomically applied hosted-instance snapshots

CREATE TABLE formation.runtime_node (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL UNIQUE REFERENCES hangar.node (id) ON DELETE RESTRICT,
    generation uuid NOT NULL,
    registration_id uuid,
    connected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    disconnected_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    pending_registration_id uuid
);


CREATE TABLE formation.registration_batch (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    generation uuid NOT NULL,
    registration_id uuid NOT NULL,
    part integer NOT NULL CHECK (part >= 0),
    final boolean NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (node_id, generation, registration_id, part)
);


CREATE TABLE formation.registered_instance (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    agent_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    generation uuid NOT NULL,
    registration_id uuid NOT NULL,
    reported_status text NOT NULL,
    thread_state text NOT NULL CHECK (thread_state IN ('available', 'unknown', 'lost')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);


CREATE INDEX registered_instance_node_idx ON formation.registered_instance (node_id, generation)
    WHERE deleted_at IS NULL;


CREATE INDEX dispatch_admission_idx ON formation.dispatch (task_id, first_sent_at)
    WHERE state_id IN (1, 2, 3, 5);


INSERT INTO formation.schema_revision (revision) VALUES (6);


INSERT INTO formation.schema_revision (revision) VALUES (7);



-- Hangar records accepted input and its pending delivery in one transaction

CREATE TABLE hangar.task_delivery_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.task_delivery_state (id, code) VALUES
    (1, 'accepted'), (2, 'started'), (3, 'delivered'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.task_delivery (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    dispatch_id uuid NOT NULL UNIQUE,
    instance_id uuid NOT NULL,
    node_id uuid NOT NULL,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    source_entry_id uuid NOT NULL,
    source_sequence bigint NOT NULL CHECK (source_sequence > 0),
    operation text NOT NULL CHECK (operation IN ('start', 'update', 'resume', 'notice')),
    request_fingerprint text NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    input_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.task_delivery_state (id) ON DELETE RESTRICT,
    attempted_at timestamptz,
    confirmed_at timestamptz,
    provider_turn_ref text,
    reason text,
    resolved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (instance_id, node_id) REFERENCES hangar.agent_instance (id, node_id) ON DELETE RESTRICT,
    CHECK (state_id = 5 OR input_entry_id IS NOT NULL),
    CHECK (state_id NOT IN (2, 3) OR (attempted_at IS NOT NULL AND confirmed_at IS NOT NULL))
);


CREATE INDEX task_delivery_pending_idx ON hangar.task_delivery (node_id, created_at, id)
    WHERE resolved_at IS NULL;


CREATE FUNCTION hangar.preserve_task_delivery() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.dispatch_id, NEW.instance_id, NEW.node_id, NEW.task_id, NEW.source_entry_id,
            NEW.source_sequence, NEW.operation, NEW.request_fingerprint, NEW.body, NEW.input_entry_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.dispatch_id, OLD.instance_id, OLD.node_id, OLD.task_id, OLD.source_entry_id,
            OLD.source_sequence, OLD.operation, OLD.request_fingerprint, OLD.body, OLD.input_entry_id, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at) THEN
        RAISE EXCEPTION 'Accepted dispatch identity, input and first effect evidence are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_delivery_input_immutable BEFORE UPDATE ON hangar.task_delivery
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_task_delivery();


CREATE TRIGGER task_delivery_no_delete BEFORE DELETE ON hangar.task_delivery
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE VIEW formation.worker_assignment AS
    SELECT b.agent_id, b.task_id, b.node_id, r.code AS role, t.status_id,
        t.active_dispatch_id, d.body AS active_dispatch_body
    FROM formation.worker_binding b JOIN formation.task_role a
        ON a.task_id = b.task_id AND a.worker_binding_id = b.id
    JOIN formation.worker_role r ON r.id = a.role_id
    JOIN formation.task t ON t.id = b.task_id
    LEFT JOIN formation.dispatch d ON d.id = t.active_dispatch_id;


INSERT INTO hangar.schema_revision (revision) VALUES (17);


INSERT INTO formation.schema_revision (revision) VALUES (8);



-- Native outcomes queue their exact Formation request with the Conversation entry

CREATE TABLE hangar.task_outcome_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.task_outcome_state (id, code) VALUES
    (1, 'pending'), (2, 'accepted'), (3, 'held');


CREATE TABLE hangar.task_outcome (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_entry_id uuid NOT NULL UNIQUE
        REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    dispatch_id uuid NOT NULL REFERENCES hangar.task_delivery (dispatch_id) ON DELETE RESTRICT,
    operation_key text NOT NULL UNIQUE,
    body jsonb CHECK (body IS NULL OR jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.task_outcome_state (id) ON DELETE RESTRICT,
    error_code text,
    attempted_at timestamptz,
    last_attempt_at timestamptz,
    accepted_at timestamptz,
    formation_entry_id uuid,
    response_status smallint,
    response_body jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (state_id = 3 OR body IS NOT NULL),
    CHECK ((state_id = 2) = (accepted_at IS NOT NULL)),
    CHECK ((state_id = 2) = (formation_entry_id IS NOT NULL))
);


CREATE INDEX task_outcome_pending_idx ON hangar.task_outcome (dispatch_id, last_attempt_at, id)
    WHERE state_id = 1;


CREATE FUNCTION hangar.preserve_task_outcome() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.conversation_entry_id, NEW.task_id, NEW.dispatch_id, NEW.operation_key, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.conversation_entry_id, OLD.task_id, OLD.dispatch_id, OLD.operation_key, OLD.body, OLD.created_at)
       OR (OLD.attempted_at IS NOT NULL AND NEW.attempted_at IS DISTINCT FROM OLD.attempted_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.accepted_at, NEW.formation_entry_id,
                NEW.response_status, NEW.response_body)
           IS DISTINCT FROM ROW(OLD.state_id, OLD.accepted_at, OLD.formation_entry_id,
                OLD.response_status, OLD.response_body)) THEN
        RAISE EXCEPTION 'Task outcome identity, request and accepted result are immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_outcome_request_immutable BEFORE UPDATE ON hangar.task_outcome
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_task_outcome();


CREATE TRIGGER task_outcome_no_delete BEFORE DELETE ON hangar.task_outcome
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (18);


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.task
    ADD CONSTRAINT task_frozen_scope_entry_fk FOREIGN KEY (id, frozen_scope_entry_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_submission_fk FOREIGN KEY (id, current_submission_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_findings_fk FOREIGN KEY (id, current_findings_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT task_current_fix_fk FOREIGN KEY (id, current_fix_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT;


INSERT INTO formation.schema_revision (revision) VALUES (9);


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.task
    ADD CONSTRAINT task_pause_entry_fk FOREIGN KEY (id, pause_entry_id)
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT;


INSERT INTO formation.schema_revision (revision) VALUES (10);



-- Stop requests and confirmations are separate durable facts in each service

CREATE TABLE formation.stop_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.stop_state (id, code) VALUES
    (1, 'pending'), (2, 'confirmed'), (3, 'uncertain');


CREATE TABLE formation.task_stop (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    entry_id uuid NOT NULL UNIQUE,
    prior_status_id smallint NOT NULL REFERENCES formation.task_status (id) ON DELETE RESTRICT,
    prior_dispatch_id uuid,
    agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid REFERENCES hangar.node (id) ON DELETE RESTRICT,
    body jsonb CHECK (body IS NULL OR jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL REFERENCES formation.stop_state (id) ON DELETE RESTRICT,
    requested_at timestamptz NOT NULL,
    cutoff_at timestamptz NOT NULL,
    stopped_at timestamptz,
    first_sent_at timestamptz,
    last_sent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, id),
    FOREIGN KEY (task_id, entry_id) REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (task_id, prior_dispatch_id) REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT,
    CHECK (prior_status_id IN (1, 2, 3, 4, 5, 6, 7, 8)),
    CHECK ((agent_id IS NULL) = (node_id IS NULL)),
    CHECK ((state_id = 2) = (stopped_at IS NOT NULL)),
    CHECK (cutoff_at = requested_at + interval '12 hours')
);


CREATE INDEX task_stop_pending_idx ON formation.task_stop (node_id, requested_at, id)
    WHERE state_id <> 2;


CREATE FUNCTION formation.preserve_stop_request() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.entry_id, NEW.prior_status_id, NEW.prior_dispatch_id,
            NEW.agent_id, NEW.node_id, NEW.body, NEW.requested_at, NEW.cutoff_at, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.entry_id, OLD.prior_status_id, OLD.prior_dispatch_id,
            OLD.agent_id, OLD.node_id, OLD.body, OLD.requested_at, OLD.cutoff_at, OLD.created_at)
       OR (OLD.first_sent_at IS NOT NULL AND NEW.first_sent_at IS DISTINCT FROM OLD.first_sent_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.stopped_at)
            IS DISTINCT FROM ROW(OLD.state_id, OLD.stopped_at)) THEN
        RAISE EXCEPTION 'Stop request, cutoff and confirmation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_stop_request_immutable BEFORE UPDATE ON formation.task_stop
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_stop_request();


CREATE TRIGGER task_stop_no_delete BEFORE DELETE ON formation.task_stop
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.task
    ADD CONSTRAINT task_current_stop_fk FOREIGN KEY (id, current_stop_id)
        REFERENCES formation.task_stop (task_id, id) ON DELETE RESTRICT;


INSERT INTO formation.schema_revision (revision) VALUES (11);



CREATE TABLE hangar.stop_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.stop_state (id, code) VALUES
    (1, 'pending'), (2, 'confirmed'), (3, 'uncertain');


CREATE TABLE hangar.task_stop_fence (
    id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    instance_id uuid NOT NULL,
    node_id uuid NOT NULL,
    target_start_dispatch_id uuid NOT NULL,
    request_fingerprint text NOT NULL,
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.stop_state (id) ON DELETE RESTRICT,
    stopped_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (instance_id, node_id) REFERENCES hangar.agent_instance (id, node_id) ON DELETE RESTRICT,
    CHECK ((state_id = 2) = (stopped_at IS NOT NULL))
);


CREATE INDEX task_stop_fence_target_idx ON hangar.task_stop_fence (target_start_dispatch_id);


CREATE INDEX task_stop_fence_pending_idx ON hangar.task_stop_fence (node_id, created_at, id)
    WHERE state_id <> 2;


CREATE FUNCTION hangar.preserve_stop_fence() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.instance_id, NEW.node_id, NEW.target_start_dispatch_id,
            NEW.request_fingerprint, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.instance_id, OLD.node_id, OLD.target_start_dispatch_id,
            OLD.request_fingerprint, OLD.body, OLD.created_at)
       OR (OLD.state_id = 2 AND ROW(NEW.state_id, NEW.stopped_at)
            IS DISTINCT FROM ROW(OLD.state_id, OLD.stopped_at)) THEN
        RAISE EXCEPTION 'Stop fence identity and confirmation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_stop_fence_immutable BEFORE UPDATE ON hangar.task_stop_fence
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_stop_fence();


CREATE TRIGGER task_stop_fence_no_delete BEFORE DELETE ON hangar.task_stop_fence
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (19);


CREATE VIEW formation.worker_stop AS
    SELECT id, task_id, agent_id, node_id, body, state_id
    FROM formation.task_stop WHERE body IS NOT NULL;


INSERT INTO formation.schema_revision (revision) VALUES (12);


CREATE TABLE formation.file_in_scope_amendment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_entry_id uuid NOT NULL REFERENCES formation.task_entry (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_entry_id, position)
);


CREATE INDEX file_in_scope_amendment_hash_idx ON formation.file_in_scope_amendment (hash);


CREATE TRIGGER file_in_scope_amendment_immutable
    BEFORE UPDATE OR DELETE ON formation.file_in_scope_amendment
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE INDEX dispatch_target_idx ON formation.dispatch (target_start_dispatch_id, source_entry_id)
    WHERE operation = 'update';


INSERT INTO formation.schema_revision (revision) VALUES (13);



-- Hangar validates updates and observes their Formation acknowledgements through a read projection

CREATE VIEW formation.worker_dispatch AS
    SELECT d.id, d.task_id, d.agent_id, d.node_id, d.state_id, d.operation,
        d.target_start_dispatch_id, d.body, t.status_id AS task_status_id, t.active_dispatch_id
    FROM formation.dispatch d JOIN formation.task t ON t.id = d.task_id;


INSERT INTO formation.schema_revision (revision) VALUES (14);



-- An immutable successor reservation becomes eligible only after its predecessor stops

CREATE TABLE formation.task_replacement (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    old_task_id uuid NOT NULL UNIQUE REFERENCES formation.task (id) ON DELETE RESTRICT,
    successor_task_id uuid NOT NULL UNIQUE REFERENCES formation.task (id) ON DELETE RESTRICT,
    successor_dispatch_id uuid NOT NULL,
    stop_id uuid NOT NULL,
    authorized_by_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    reason text NOT NULL CHECK (length(btrim(reason)) > 0),
    activated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (old_task_id, stop_id)
        REFERENCES formation.task_stop (task_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (successor_task_id, successor_dispatch_id)
        REFERENCES formation.dispatch (task_id, id) ON DELETE RESTRICT,
    CHECK (old_task_id <> successor_task_id)
);


CREATE INDEX task_replacement_held_idx ON formation.task_replacement (stop_id)
    WHERE activated_at IS NULL;


CREATE FUNCTION formation.preserve_task_replacement() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.old_task_id, NEW.successor_task_id, NEW.successor_dispatch_id,
            NEW.stop_id, NEW.authorized_by_id, NEW.reason, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.old_task_id, OLD.successor_task_id, OLD.successor_dispatch_id,
            OLD.stop_id, OLD.authorized_by_id, OLD.reason, OLD.created_at)
       OR (OLD.activated_at IS NOT NULL AND NEW.activated_at IS DISTINCT FROM OLD.activated_at) THEN
        RAISE EXCEPTION 'Successor reservation and activation are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_replacement_immutable BEFORE UPDATE ON formation.task_replacement
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_replacement();


CREATE TRIGGER task_replacement_no_delete BEFORE DELETE ON formation.task_replacement
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (15);



-- Task admission checks durable safety evidence without scanning unrelated deliveries

CREATE INDEX task_delivery_task_idx ON hangar.task_delivery (task_id, dispatch_id);


INSERT INTO hangar.schema_revision (revision) VALUES (20);



-- Formation retains retirement fences independently of Hangar's membership transaction

CREATE TABLE formation.retirement_fence_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO formation.retirement_fence_state (id, code) VALUES
    (1, 'fenced'), (2, 'released'), (3, 'committed');


CREATE TABLE formation.retirement_fence (
    id uuid PRIMARY KEY,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    membership_revision bigint NOT NULL CHECK (membership_revision > 0),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES formation.retirement_fence_state (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE UNIQUE INDEX retirement_fence_active_node_idx ON formation.retirement_fence (node_id)
    WHERE state_id = 1;


CREATE INDEX worker_binding_node_idx ON formation.worker_binding (node_id, task_id);


CREATE FUNCTION formation.preserve_retirement_fence() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.node_id, NEW.membership_revision, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.node_id, OLD.membership_revision, OLD.created_at)
       OR (OLD.state_id IN (2, 3) AND NEW.state_id <> OLD.state_id) THEN
        RAISE EXCEPTION 'Retirement fence identity and final state are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER retirement_fence_immutable BEFORE UPDATE ON formation.retirement_fence
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_retirement_fence();


CREATE TRIGGER retirement_fence_no_delete BEFORE DELETE ON formation.retirement_fence
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (16);



-- Hangar persists removal intent before contacting Formation, including reconciliation state

CREATE TABLE hangar.node_retirement_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.node_retirement_state (id, code) VALUES
    (1, 'preparing'), (2, 'releasing'), (3, 'blocked'),
    (4, 'local_committed'), (5, 'complete');


CREATE TABLE hangar.node_retirement (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    operation_receipt_id uuid NOT NULL UNIQUE
        REFERENCES hangar.operation_receipt (id) ON DELETE RESTRICT,
    membership_revision bigint NOT NULL CHECK (membership_revision > 0),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.node_retirement_state (id) ON DELETE RESTRICT,
    retired_coordinator_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    committed_revision bigint,
    committed_at timestamptz,
    failure_status smallint CHECK (failure_status IN (409, 412)),
    failure_body jsonb CHECK (failure_body IS NULL OR jsonb_typeof(failure_body) = 'object'),
    last_attempt_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (node_id, id),
    CHECK ((state_id IN (2, 3)) = (failure_body IS NOT NULL)),
    CHECK ((failure_body IS NULL) = (failure_status IS NULL)),
    CHECK ((state_id IN (4, 5)) = (committed_at IS NOT NULL)),
    CHECK ((committed_at IS NULL) = (committed_revision IS NULL)),
    CHECK (committed_revision IS NULL OR committed_revision = membership_revision + 1)
);


CREATE UNIQUE INDEX node_retirement_pending_node_idx ON hangar.node_retirement (node_id)
    WHERE state_id IN (1, 2, 4);


CREATE INDEX node_retirement_recovery_idx ON hangar.node_retirement (last_attempt_at, created_at, id)
    WHERE state_id IN (1, 2, 4);


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.node
    ADD CONSTRAINT node_removal_operation_fk
    FOREIGN KEY (id, removal_operation_id) REFERENCES hangar.node_retirement (node_id, id)
    DEFERRABLE INITIALLY DEFERRED;


CREATE FUNCTION hangar.preserve_node_retirement() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.node_id, NEW.operation_receipt_id, NEW.membership_revision, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.node_id, OLD.operation_receipt_id, OLD.membership_revision, OLD.created_at)
       OR (OLD.state_id IN (3, 5) AND NEW IS DISTINCT FROM OLD)
       OR (OLD.state_id = 1 AND NEW.state_id NOT IN (1, 2, 4))
       OR (OLD.state_id = 2 AND NEW.state_id NOT IN (2, 3))
       OR (OLD.state_id = 4 AND NEW.state_id NOT IN (4, 5))
       OR (OLD.committed_at IS NOT NULL AND ROW(NEW.committed_at, NEW.committed_revision, NEW.retired_coordinator_id)
            IS DISTINCT FROM ROW(OLD.committed_at, OLD.committed_revision, OLD.retired_coordinator_id))
       OR (OLD.failure_body IS NOT NULL AND ROW(NEW.failure_status, NEW.failure_body)
            IS DISTINCT FROM ROW(OLD.failure_status, OLD.failure_body)) THEN
        RAISE EXCEPTION 'Node removal identity and recorded outcome are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER node_retirement_immutable BEFORE UPDATE ON hangar.node_retirement
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_node_retirement();


CREATE TRIGGER node_retirement_no_delete BEFORE DELETE ON hangar.node_retirement
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (21);



-- Library document metadata retains exact immutable file citations through edits and removal

INSERT INTO formation.library (project_id) VALUES (NULL) ON CONFLICT DO NOTHING;


CREATE TABLE formation.document (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE formation.document_revision (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    document_id uuid NOT NULL REFERENCES formation.document (id) ON DELETE RESTRICT,
    revision bigint NOT NULL CHECK (revision > 0),
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    actor_kind_id smallint NOT NULL REFERENCES formation.actor_kind (id) ON DELETE RESTRICT,
    actor_agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, revision),
    CHECK ((actor_kind_id = 2) = (actor_agent_id IS NOT NULL))
);


-- Cyclic references are installed after both tables exist
ALTER TABLE formation.document
    ADD CONSTRAINT document_current_revision_fk
    FOREIGN KEY (id, revision) REFERENCES formation.document_revision (document_id, revision)
    DEFERRABLE INITIALLY DEFERRED;


CREATE TABLE formation.document_in_library (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    library_id uuid NOT NULL REFERENCES formation.library (id) ON DELETE RESTRICT,
    document_id uuid NOT NULL UNIQUE REFERENCES formation.document (id) ON DELETE RESTRICT,
    removed_actor_kind_id smallint REFERENCES formation.actor_kind (id) ON DELETE RESTRICT,
    removed_actor_agent_id uuid REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((deleted_at IS NULL) = (removed_actor_kind_id IS NULL)),
    CHECK ((COALESCE(removed_actor_kind_id, 0) = 2) = (removed_actor_agent_id IS NOT NULL))
);


CREATE INDEX document_in_library_active_idx ON formation.document_in_library (library_id, document_id)
    WHERE deleted_at IS NULL;


CREATE INDEX document_revision_hash_idx ON formation.document_revision (hash, id);


CREATE TRIGGER document_revision_immutable BEFORE UPDATE OR DELETE ON formation.document_revision
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE FUNCTION formation.preserve_document_identity() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.created_at) IS DISTINCT FROM ROW(OLD.id, OLD.created_at)
       OR (NEW.revision <> OLD.revision AND NEW.revision <> OLD.revision + 1) THEN
        RAISE EXCEPTION 'Document identity and prior revisions are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER document_identity_immutable BEFORE UPDATE ON formation.document
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_document_identity();


CREATE TRIGGER document_no_delete BEFORE DELETE ON formation.document
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE FUNCTION formation.preserve_document_membership() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.library_id, NEW.document_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.library_id, OLD.document_id, OLD.created_at)
       OR (OLD.deleted_at IS NOT NULL AND NEW IS DISTINCT FROM OLD) THEN
        RAISE EXCEPTION 'Document membership and recorded removal are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER document_membership_immutable BEFORE UPDATE ON formation.document_in_library
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_document_membership();


CREATE TRIGGER document_membership_no_delete BEFORE DELETE ON formation.document_in_library
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (17);


INSERT INTO hangar.schema_revision (revision) VALUES (22);



CREATE VIEW formation.attachment_reference AS
    SELECT id, hash, filename FROM formation.task_attachment
    UNION ALL
    SELECT id, hash, filename FROM formation.file_in_scope_amendment
    UNION ALL
    SELECT id, hash, filename FROM formation.document_revision;


INSERT INTO formation.schema_revision (revision) VALUES (18);



-- Original Commander messages remain separate from prepared coding-tool prompts

CREATE TABLE hangar.chat_platform (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.chat_platform (id, code) VALUES (1, 'telegram'), (2, 'discord');


CREATE TABLE hangar.chat_account (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    platform_id smallint NOT NULL REFERENCES hangar.chat_platform (id) ON DELETE RESTRICT,
    external_account_id text NOT NULL CHECK (length(external_account_id) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (platform_id, external_account_id),
    UNIQUE (instance_id, platform_id),
    UNIQUE (id, instance_id)
);


CREATE TRIGGER chat_account_immutable BEFORE UPDATE OR DELETE ON hangar.chat_account
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.chat_inbox (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL UNIQUE REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    latest_sequence bigint NOT NULL DEFAULT 0 CHECK (latest_sequence >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.inbound_message (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL,
    account_id uuid NOT NULL,
    platform_message_id text NOT NULL CHECK (length(platform_message_id) > 0),
    dm_id text NOT NULL CHECK (length(dm_id) > 0),
    sender_handle text NOT NULL,
    text text NOT NULL,
    arrival_sequence bigint NOT NULL CHECK (arrival_sequence > 0),
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT now(),
    is_dm boolean NOT NULL DEFAULT true,
    topic_id bigint CHECK (topic_id IS NULL OR (topic_id > 0 AND NOT is_dm)),
    FOREIGN KEY (account_id, instance_id)
        REFERENCES hangar.chat_account (id, instance_id) ON DELETE RESTRICT,
    UNIQUE (account_id, dm_id, platform_message_id),
    UNIQUE (instance_id, arrival_sequence)
);


CREATE INDEX inbound_message_latest_idx
    ON hangar.inbound_message (instance_id, arrival_sequence DESC);


CREATE TRIGGER inbound_message_immutable BEFORE UPDATE OR DELETE ON hangar.inbound_message
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.inbound_attachment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 1024),
    remote_id text NOT NULL CHECK (length(remote_id) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (message_id, position)
);


CREATE TRIGGER inbound_attachment_immutable BEFORE UPDATE OR DELETE ON hangar.inbound_attachment
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.file_in_inbound_attachment (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    inbound_attachment_id uuid NOT NULL UNIQUE
        REFERENCES hangar.inbound_attachment (id) ON DELETE RESTRICT,
    hash text NOT NULL REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX file_in_inbound_attachment_hash_idx ON hangar.file_in_inbound_attachment (hash);


CREATE TRIGGER file_in_inbound_attachment_immutable
    BEFORE UPDATE OR DELETE ON hangar.file_in_inbound_attachment
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.inbound_delivery_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.inbound_delivery_state (id, code) VALUES
    (1, 'pending'), (2, 'ready'), (3, 'accepted'), (4, 'stalled');


CREATE TABLE hangar.inbound_delivery (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL UNIQUE REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES hangar.inbound_delivery_state (id) ON DELETE RESTRICT,
    prepared_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((state_id = 3) = (prepared_entry_id IS NOT NULL)),
    last_attempt_at timestamptz,
    retry_at timestamptz,
    attempt_count bigint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0)
);


CREATE INDEX inbound_delivery_pending_idx ON hangar.inbound_delivery (created_at, id)
    WHERE state_id <> 3;


-- Cyclic references are installed after both tables exist
ALTER TABLE hangar.conversation_entry
    ADD CONSTRAINT conversation_source_message_fk
    FOREIGN KEY (source_message_id) REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT;


CREATE VIEW hangar.attachment_reference AS
    SELECT id, hash, filename FROM hangar.file_in_conversation_entry
    UNION ALL
    SELECT f.id, f.hash, a.filename FROM hangar.file_in_inbound_attachment f
        JOIN hangar.inbound_attachment a ON a.id = f.inbound_attachment_id;


INSERT INTO hangar.schema_revision (revision) VALUES (23);



-- Shared Memory is append-only and can cite only original Commander DMs

CREATE TABLE hangar.memory_kind (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.memory_kind (id, code) VALUES
    (1, 'dictionary'), (2, 'preference'), (3, 'decision');


CREATE TABLE hangar.memory_certainty (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.memory_certainty (id, code) VALUES (1, 'confirmed'), (2, 'tentative');


CREATE TABLE hangar.shared_memory (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    cluster_id uuid NOT NULL,
    kind_id smallint NOT NULL REFERENCES hangar.memory_kind (id) ON DELETE RESTRICT,
    text text NOT NULL CHECK (length(btrim(text)) > 0),
    term text,
    scope text NOT NULL CHECK (scope IN ('cluster', 'project')),
    project_id uuid REFERENCES formation.project (id) ON DELETE RESTRICT,
    certainty_id smallint NOT NULL REFERENCES hangar.memory_certainty (id) ON DELETE RESTRICT,
    source_message_id uuid NOT NULL REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    supporting_text text NOT NULL CHECK (length(btrim(supporting_text)) > 0),
    supersedes_id uuid REFERENCES hangar.shared_memory (id) ON DELETE RESTRICT,
    search_text tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(term, '') || ' ' || text)
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind_id = 1) = (term IS NOT NULL)),
    CHECK (term IS NULL OR length(btrim(term)) > 0),
    CHECK ((scope = 'project') = (project_id IS NOT NULL)),
    CHECK (supersedes_id IS DISTINCT FROM id)
);


CREATE INDEX shared_memory_recall_idx
    ON hangar.shared_memory (cluster_id, project_id, certainty_id, created_at DESC, id DESC);


CREATE INDEX shared_memory_dictionary_idx
    ON hangar.shared_memory (cluster_id, lower(term)) WHERE kind_id = 1;


CREATE INDEX shared_memory_search_idx ON hangar.shared_memory USING gin (search_text);


CREATE UNIQUE INDEX shared_memory_correction_idx
    ON hangar.shared_memory (supersedes_id) WHERE supersedes_id IS NOT NULL;


CREATE FUNCTION hangar.check_memory_source() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM hangar.inbound_message m
        JOIN hangar.agent_instance a ON a.id = m.instance_id
        WHERE m.id = NEW.source_message_id AND a.cluster_id = NEW.cluster_id
            AND a.base_group_id IN (1, 2) AND strpos(m.text, NEW.supporting_text) > 0
    ) THEN
        RAISE EXCEPTION 'Memory must cite exact wording in an original Commander DM'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.supersedes_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM hangar.shared_memory p WHERE p.id = NEW.supersedes_id
            AND p.cluster_id = NEW.cluster_id AND p.kind_id = NEW.kind_id
            AND p.project_id IS NOT DISTINCT FROM NEW.project_id
            AND lower(p.term) IS NOT DISTINCT FROM lower(NEW.term)
    ) THEN
        RAISE EXCEPTION 'A correction must retain its memory subject and scope'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER shared_memory_source BEFORE INSERT ON hangar.shared_memory
    FOR EACH ROW EXECUTE FUNCTION hangar.check_memory_source();


CREATE TRIGGER shared_memory_immutable BEFORE UPDATE OR DELETE ON hangar.shared_memory
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (24);



-- Chat cursors and delivery evidence survive process restarts

CREATE TABLE hangar.chat_account_state (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    account_id uuid NOT NULL UNIQUE REFERENCES hangar.chat_account (id) ON DELETE RESTRICT,
    cursor bigint CHECK (cursor >= 0),
    state text NOT NULL DEFAULT 'connecting' CHECK (state IN ('connecting', 'online', 'offline', 'error')),
    error_code text,
    observed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);


CREATE TABLE hangar.chat_send_state (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.chat_send_state (id, code) VALUES
    (1, 'pending'), (2, 'sending'), (3, 'delivered'), (4, 'uncertain'), (5, 'rejected');


CREATE TABLE hangar.outgoing_message (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    instance_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    conversation_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id) ON DELETE RESTRICT,
    source_message_id uuid REFERENCES hangar.inbound_message (id) ON DELETE RESTRICT,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.chat_send_state (id) ON DELETE RESTRICT,
    account_id uuid REFERENCES hangar.chat_account (id) ON DELETE RESTRICT,
    dm_id text,
    selected_at timestamptz,
    delivered_at timestamptz,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((account_id IS NULL) = (dm_id IS NULL)),
    CHECK ((account_id IS NULL) = (selected_at IS NULL)),
    CHECK ((state_id = 3) = (delivered_at IS NOT NULL)),
    CHECK (dm_id IS NULL OR length(dm_id) > 0)
);


CREATE INDEX outgoing_message_pending_idx ON hangar.outgoing_message (instance_id, created_at, id)
    WHERE state_id IN (1, 2, 4);


CREATE FUNCTION hangar.preserve_outgoing_message() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (
            SELECT 1 FROM hangar.conversation_entry e
            JOIN hangar.conversation c ON c.id = e.conversation_id
            JOIN hangar.agent_instance a ON a.id = c.instance_id
            WHERE e.id = NEW.conversation_entry_id AND a.id = NEW.instance_id
                AND a.base_group_id IN (1, 2)
                AND e.source_message_id IS NOT DISTINCT FROM NEW.source_message_id
        ) THEN
            RAISE EXCEPTION 'A chat reply belongs to its user-facing instance and original source'
                USING ERRCODE = '23514';
        END IF;
    ELSE
        IF ROW(NEW.id, NEW.instance_id, NEW.conversation_entry_id, NEW.source_message_id, NEW.created_at)
           IS DISTINCT FROM ROW(OLD.id, OLD.instance_id, OLD.conversation_entry_id, OLD.source_message_id, OLD.created_at)
           OR (OLD.selected_at IS NOT NULL AND ROW(NEW.account_id, NEW.dm_id, NEW.selected_at)
               IS DISTINCT FROM ROW(OLD.account_id, OLD.dm_id, OLD.selected_at))
           OR (OLD.state_id IN (3, 5) AND NEW.state_id <> OLD.state_id)
           OR (OLD.state_id = 4 AND NEW.state_id IN (1, 2)) THEN
            RAISE EXCEPTION 'Chat source, selected destination and final delivery evidence are immutable'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER outgoing_message_identity BEFORE INSERT OR UPDATE ON hangar.outgoing_message
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_outgoing_message();


CREATE TRIGGER outgoing_message_no_delete BEFORE DELETE ON hangar.outgoing_message
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


CREATE TABLE hangar.outgoing_part (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    message_id uuid NOT NULL REFERENCES hangar.outgoing_message (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 0),
    kind text NOT NULL CHECK (kind IN ('text', 'file')),
    text text,
    hash text REFERENCES file_store.stored_file (hash) ON DELETE RESTRICT,
    filename text,
    state_id smallint NOT NULL DEFAULT 1 REFERENCES hangar.chat_send_state (id) ON DELETE RESTRICT,
    first_attempt_at timestamptz,
    last_attempt_at timestamptz,
    attempt_count bigint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    retry_at timestamptz,
    external_message_id text,
    error_code text,
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (message_id, position),
    CHECK (CASE kind WHEN 'text' THEN text IS NOT NULL AND length(text) > 0 AND hash IS NULL AND filename IS NULL
        ELSE text IS NULL AND hash IS NOT NULL AND filename IS NOT NULL AND length(filename) BETWEEN 1 AND 1024 END),
    CHECK ((state_id = 3) = (external_message_id IS NOT NULL)),
    CHECK ((state_id = 3) = (delivered_at IS NOT NULL)),
    CHECK (last_attempt_at IS NULL OR first_attempt_at IS NOT NULL)
);


CREATE INDEX outgoing_part_pending_idx ON hangar.outgoing_part (retry_at, message_id, position)
    WHERE state_id = 1;


CREATE FUNCTION hangar.preserve_outgoing_part() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.message_id, NEW.position, NEW.kind, NEW.text, NEW.hash, NEW.filename, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.message_id, OLD.position, OLD.kind, OLD.text, OLD.hash, OLD.filename, OLD.created_at)
       OR (OLD.first_attempt_at IS NOT NULL AND NEW.first_attempt_at IS DISTINCT FROM OLD.first_attempt_at)
       OR (OLD.state_id IN (3, 5) AND NEW.state_id <> OLD.state_id)
           OR (OLD.state_id = 4 AND NEW.state_id IN (1, 2))
       OR (OLD.state_id = 3 AND ROW(NEW.external_message_id, NEW.delivered_at)
           IS DISTINCT FROM ROW(OLD.external_message_id, OLD.delivered_at)) THEN
        RAISE EXCEPTION 'Chat message parts and final receipts are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER outgoing_part_immutable BEFORE UPDATE ON hangar.outgoing_part
    FOR EACH ROW EXECUTE FUNCTION hangar.preserve_outgoing_part();


CREATE TRIGGER outgoing_part_no_delete BEFORE DELETE ON hangar.outgoing_part
    FOR EACH ROW EXECUTE FUNCTION hangar.reject_immutable_change();


INSERT INTO hangar.schema_revision (revision) VALUES (25);



-- Subscription periods retain which newly appended Task entries an agent followed

CREATE TABLE formation.task_follower (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    agent_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    after_sequence bigint NOT NULL CHECK (after_sequence >= 1),
    through_sequence bigint,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((deleted_at IS NULL) = (through_sequence IS NULL)),
    CHECK (through_sequence IS NULL OR through_sequence >= after_sequence),
    UNIQUE (task_id, id)
);


CREATE UNIQUE INDEX task_follower_active_idx ON formation.task_follower (task_id, agent_id)
    WHERE deleted_at IS NULL;


CREATE INDEX task_follower_agent_idx ON formation.task_follower (agent_id, task_id)
    WHERE deleted_at IS NULL;


CREATE FUNCTION formation.preserve_task_follower() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND (
        ROW(NEW.id, NEW.task_id, NEW.agent_id, NEW.after_sequence, NEW.created_at)
        IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.agent_id, OLD.after_sequence, OLD.created_at)
        OR (OLD.deleted_at IS NOT NULL AND ROW(NEW.through_sequence, NEW.deleted_at)
            IS DISTINCT FROM ROW(OLD.through_sequence, OLD.deleted_at))
    ) THEN
        RAISE EXCEPTION 'A subscription period retains its Task, agent and accepted sequence range'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM hangar.formation_instance a
               WHERE a.id = NEW.agent_id AND a.base_group_id = 4)
       AND NOT EXISTS (SELECT 1 FROM formation.worker_binding b
                       WHERE b.agent_id = NEW.agent_id AND b.task_id = NEW.task_id) THEN
        RAISE EXCEPTION 'A Drone follows only its lifetime Task' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_follower_period BEFORE INSERT OR UPDATE ON formation.task_follower
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_follower();


CREATE TRIGGER task_follower_no_delete BEFORE DELETE ON formation.task_follower
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


INSERT INTO formation.schema_revision (revision) VALUES (19);


-- Follower delivery has its own outbox and never acquires a Task worker role

CREATE TABLE formation.task_notice (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    task_id uuid NOT NULL REFERENCES formation.task (id) ON DELETE RESTRICT,
    agent_id uuid NOT NULL REFERENCES hangar.agent_instance (id) ON DELETE RESTRICT,
    node_id uuid NOT NULL REFERENCES hangar.node (id) ON DELETE RESTRICT,
    follower_id uuid NOT NULL,
    source_entry_id uuid NOT NULL,
    source_sequence bigint NOT NULL CHECK (source_sequence > 0),
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    state_id smallint NOT NULL DEFAULT 1
        REFERENCES formation.dispatch_state (id) ON DELETE RESTRICT,
    conversation_entry_id uuid,
    provider_turn_ref text,
    reason text,
    first_sent_at timestamptz,
    last_sent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (task_id, follower_id) REFERENCES formation.task_follower (task_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (task_id, source_entry_id) REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT,
    UNIQUE (agent_id, source_entry_id)
);


CREATE INDEX task_notice_pending_idx ON formation.task_notice (node_id, created_at, id)
    WHERE state_id IN (1, 2, 3, 5);


CREATE INDEX task_notice_order_idx ON formation.task_notice (agent_id, task_id, source_sequence)
    WHERE state_id IN (1, 2, 3, 5);


CREATE FUNCTION formation.preserve_task_notice() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.id, NEW.task_id, NEW.agent_id, NEW.node_id, NEW.follower_id, NEW.source_entry_id,
           NEW.source_sequence, NEW.body, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.task_id, OLD.agent_id, OLD.node_id, OLD.follower_id, OLD.source_entry_id,
           OLD.source_sequence, OLD.body, OLD.created_at)
       OR (OLD.first_sent_at IS NOT NULL AND NEW.first_sent_at IS DISTINCT FROM OLD.first_sent_at) THEN
        RAISE EXCEPTION 'A follower notice retains its accepted recipient, source and payload'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;


CREATE TRIGGER task_notice_immutable BEFORE UPDATE ON formation.task_notice
    FOR EACH ROW EXECUTE FUNCTION formation.preserve_task_notice();


CREATE TRIGGER task_notice_no_delete BEFORE DELETE ON formation.task_notice
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE FUNCTION formation.publish_task_notice() RETURNS trigger
    LANGUAGE plpgsql AS $$
DECLARE
    follower record;
    notice_id uuid;
    notice_payload jsonb;
BEGIN
    notice_payload := jsonb_build_object(
        'comment', jsonb_build_object(
            'kind', (SELECT code FROM formation.task_entry_kind WHERE id = NEW.kind_id),
            'status', (SELECT code FROM formation.task_status WHERE id = NEW.to_status_id),
            'comment', NEW.payload->>'comment',
            'links', NEW.links,
            'amendment', NEW.amendment
        )::text,
        'attachments', COALESCE(NEW.payload->'attachments', '[]'::jsonb)
    );
    FOR follower IN
        SELECT f.id, f.agent_id, a.node_id FROM formation.task_follower f
        JOIN hangar.formation_instance a ON a.id = f.agent_id
        WHERE f.task_id = NEW.task_id AND f.after_sequence < NEW.sequence
          AND (f.through_sequence IS NULL OR NEW.sequence <= f.through_sequence)
          AND a.ended_at IS NULL AND a.node_retired_at IS NULL
          AND f.agent_id IS DISTINCT FROM NEW.actor_agent_id
          AND NOT EXISTS (SELECT 1 FROM formation.dispatch d
              WHERE d.agent_id = f.agent_id AND d.source_entry_id = NEW.id)
    LOOP
        notice_id := uuidv7();
        INSERT INTO formation.task_notice
            (id, task_id, agent_id, node_id, follower_id, source_entry_id, source_sequence, body)
        VALUES (notice_id, NEW.task_id, follower.agent_id, follower.node_id, follower.id, NEW.id, NEW.sequence,
            jsonb_build_object('type', 'notice', 'dispatch_id', notice_id, 'task_id', NEW.task_id,
                'agent_id', follower.agent_id, 'source_entry_id', NEW.id, 'source_sequence', NEW.sequence,
                'payload', notice_payload));
    END LOOP;
    RETURN NULL;
END;
$$;


-- Defer until worker dispatches and attachments from the same transaction exist
CREATE CONSTRAINT TRIGGER task_entry_followers AFTER INSERT ON formation.task_entry
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION formation.publish_task_notice();


CREATE VIEW formation.follower_notice AS
    SELECT id, task_id, agent_id, node_id, source_entry_id, source_sequence, body, state_id
    FROM formation.task_notice;


INSERT INTO formation.schema_revision (revision) VALUES (20);


INSERT INTO hangar.schema_revision (revision) VALUES (26);


INSERT INTO hangar.schema_revision (revision) VALUES (27);



-- Direct coding instances

INSERT INTO hangar.base_group (id, code, cardinality, worker_eligible)
VALUES (5, 'direct', 'many', false);


INSERT INTO hangar.schema_revision (revision) VALUES (28);



-- Original Coding client input

ALTER TABLE hangar.conversation_entry
    ADD COLUMN commander_text text,
    ADD CHECK (commander_text IS NULL OR
        (kind_id = 1 AND actor_kind_id = 1 AND source_message_id IS NULL AND task_id IS NULL));


INSERT INTO hangar.schema_revision (revision) VALUES (29);



-- Native Coding requests

CREATE TABLE hangar.coding_request (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    turn_id uuid NOT NULL REFERENCES hangar.thread_turn (id) ON DELETE RESTRICT,
    question_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id),
    prompt jsonb NOT NULL,
    choice text,
    answer_key uuid UNIQUE,
    answer_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    CHECK ((choice IS NULL) = (answer_entry_id IS NULL)),
    CHECK ((choice IS NULL) = (answer_key IS NULL)),
    CHECK (choice IS NULL OR closed_at IS NOT NULL)
);


CREATE INDEX coding_request_turn_idx ON hangar.coding_request (turn_id, created_at, id);


INSERT INTO hangar.schema_revision (revision) VALUES (30);



-- Project Manager requests

CREATE TABLE formation.project_request (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    project_id uuid NOT NULL REFERENCES formation.project (id) ON DELETE RESTRICT,
    manager_id uuid NOT NULL,
    node_id uuid NOT NULL,
    body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);


CREATE INDEX project_request_manager_idx
    ON formation.project_request (manager_id, created_at, id);


CREATE TRIGGER project_request_immutable
    BEFORE UPDATE OR DELETE ON formation.project_request
    FOR EACH ROW EXECUTE FUNCTION formation.reject_immutable_change();


CREATE VIEW formation.manager_request AS
    SELECT id, project_id, manager_id, node_id, body, created_at
    FROM formation.project_request;


CREATE VIEW hangar.project_request_turn AS
    SELECT t.request_id, t.instance_id, t.input_entry_id, t.output_entry_id,
        s.code AS state, t.error_code, t.stop_reason, e.conversation_id
    FROM hangar.thread_turn t JOIN hangar.conversation_entry e ON e.id = t.input_entry_id
    JOIN hangar.turn_state s ON s.id = t.state_id
    WHERE e.task_id IS NULL AND e.dispatch_id = t.request_id;


ALTER TABLE formation.task ADD COLUMN project_request_id uuid
    REFERENCES formation.project_request (id) ON DELETE RESTRICT;


CREATE INDEX task_project_request_idx ON formation.task (project_request_id)
    WHERE project_request_id IS NOT NULL;


INSERT INTO formation.schema_revision (revision) VALUES (21);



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


INSERT INTO hangar.schema_revision (revision) VALUES (32);
