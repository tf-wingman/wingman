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
    updated_at timestamptz NOT NULL DEFAULT now()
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
    CHECK ((conversation_id IS NULL) = (conversation_entry_id IS NULL))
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
        REFERENCES formation.task_entry (task_id, id) ON DELETE RESTRICT
);


CREATE INDEX dispatch_backlog_idx ON formation.dispatch (node_id, created_at, id)
    WHERE state_id IN (1, 2, 5);


ALTER TABLE formation.task ADD CONSTRAINT task_active_dispatch_fk
    FOREIGN KEY (id, active_dispatch_id) REFERENCES formation.dispatch (task_id, id)
    DEFERRABLE INITIALLY DEFERRED;


ALTER TABLE formation.task_entry ADD CONSTRAINT task_entry_start_dispatch_fk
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
       OR (OLD.status_id IN (9, 10, 11, 13) AND NEW.status_id <> OLD.status_id) THEN
        RAISE EXCEPTION 'Task identity and terminal status are immutable' USING ERRCODE = '23514';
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
