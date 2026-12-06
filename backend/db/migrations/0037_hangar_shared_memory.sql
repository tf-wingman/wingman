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
