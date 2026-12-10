-- Persist only the bounded work evidence that appears in a Coding turn.

ALTER TABLE hangar.thread_turn ADD COLUMN work jsonb
    CHECK (work IS NULL OR (jsonb_typeof(work) = 'object' AND octet_length(work::text) <= 6291456));


CREATE OR REPLACE FUNCTION hangar.preserve_turn_input() RETURNS trigger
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


INSERT INTO hangar.schema_revision (revision) VALUES (32);
