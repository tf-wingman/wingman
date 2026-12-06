-- Owners expose only the immutable source identity, content hash and original filename

CREATE VIEW hangar.attachment_reference AS
    SELECT id, hash, filename FROM hangar.file_in_conversation_entry;


INSERT INTO hangar.schema_revision (revision) VALUES (22);



CREATE VIEW formation.attachment_reference AS
    SELECT id, hash, filename FROM formation.task_attachment
    UNION ALL
    SELECT id, hash, filename FROM formation.file_in_scope_amendment
    UNION ALL
    SELECT id, hash, filename FROM formation.document_revision;


INSERT INTO formation.schema_revision (revision) VALUES (18);
