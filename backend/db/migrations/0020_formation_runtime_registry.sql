-- One current connection generation per node, with atomically applied hosted-instance snapshots

CREATE TABLE formation.runtime_node (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    node_id uuid NOT NULL UNIQUE REFERENCES hangar.node (id) ON DELETE RESTRICT,
    generation uuid NOT NULL,
    registration_id uuid,
    connected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    disconnected_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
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


ALTER TABLE formation.dispatch
    ADD COLUMN first_sent_at timestamptz,
    ADD COLUMN last_sent_at timestamptz;


CREATE INDEX dispatch_admission_idx ON formation.dispatch (task_id, first_sent_at)
    WHERE state_id IN (1, 2, 3, 5);


INSERT INTO formation.schema_revision (revision) VALUES (6);
