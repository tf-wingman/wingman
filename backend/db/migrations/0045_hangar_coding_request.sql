CREATE TABLE hangar.coding_request (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    turn_id uuid NOT NULL REFERENCES hangar.thread_turn (id) ON DELETE RESTRICT,
    question_entry_id uuid NOT NULL UNIQUE REFERENCES hangar.conversation_entry (id),
    prompt jsonb NOT NULL,
    choice text,
    answer_key uuid UNIQUE,
    answer_entry_id uuid UNIQUE REFERENCES hangar.conversation_entry (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    CHECK ((choice IS NULL) = (answer_entry_id IS NULL)),
    CHECK ((choice IS NULL) = (answer_key IS NULL)),
    CHECK (choice IS NULL OR closed_at IS NOT NULL)
);


CREATE INDEX coding_request_turn_idx ON hangar.coding_request (turn_id, created_at, id);


INSERT INTO hangar.schema_revision (revision) VALUES (30);
