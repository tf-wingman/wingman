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
