# File Store service

File Store keeps immutable attachments on disk or in S3 and retrieves them by
content hash. Hangar and Formation use those references to share the same
bytes across nodes.

## Modules

- [File Storage](FILE_STORE_STORAGE.md) — Uploads, checksum deduplication, filenames, and retrieval.

[File Store API payloads](FILE_STORE_API.md)
