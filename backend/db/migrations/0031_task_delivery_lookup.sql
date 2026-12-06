-- Task admission checks durable safety evidence without scanning unrelated deliveries

CREATE INDEX task_delivery_task_idx ON hangar.task_delivery (task_id, dispatch_id);


INSERT INTO hangar.schema_revision (revision) VALUES (20);
