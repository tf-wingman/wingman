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
