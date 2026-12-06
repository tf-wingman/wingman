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


ALTER TABLE formation.document ADD CONSTRAINT document_current_revision_fk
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
