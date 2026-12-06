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
