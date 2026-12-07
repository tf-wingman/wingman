ALTER TABLE hangar.inbound_message
    ADD COLUMN is_dm boolean NOT NULL DEFAULT true,
    ADD COLUMN topic_id bigint CHECK (topic_id IS NULL OR (topic_id > 0 AND NOT is_dm)),
    DROP CONSTRAINT inbound_message_account_id_platform_message_id_key,
    ADD UNIQUE (account_id, dm_id, platform_message_id);


INSERT INTO hangar.schema_revision (revision) VALUES (27);
