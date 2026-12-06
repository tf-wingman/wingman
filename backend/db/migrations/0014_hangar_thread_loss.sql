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
