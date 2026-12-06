-- Hosted instances bind immutable catalog revisions and singleton responsibility

CREATE TABLE hangar.instance_status (
    id smallint PRIMARY KEY,
    code text NOT NULL UNIQUE
);


INSERT INTO hangar.instance_status (id, code) VALUES
    (1, 'provisioning'), (2, 'idle'), (3, 'running'),
    (4, 'paused'), (5, 'uncertain'), (6, 'ended');


ALTER TABLE hangar.node ADD CONSTRAINT node_id_cluster_unique UNIQUE (id, cluster_id);


ALTER TABLE hangar.agent_group_revision
    ADD CONSTRAINT agent_group_revision_id_base_unique UNIQUE (id, base_group_id);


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
