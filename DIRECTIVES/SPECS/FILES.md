# Files service

Files stores immutable attachments on disk or in S3 and retrieves them by
content hash. Wingman and Formation use those references to share the same
bytes across nodes.

## Specifications

- [File storage](FILES_STORAGE.md) — Uploads, checksum deduplication, filenames, and retrieval.
- [Files API payloads](FILES_API.md)
