# File Store backend

Implement File Storage behind the File Store FastAPI app. It publishes verified immutable bytes, serves bounded previews and original downloads, and owns the catalog used by the webapp and CLI. Use [the common contract](BACKEND_API.md) and the [immutable attachment rules](../SPECS/FILE_STORE_STORAGE.md).

## HTTP payloads

Proposed hash contract for all three services is SHA-256 over the original byte sequence, encoded as exactly 64 lowercase hexadecimal characters. Transport metadata, filenames and media types do not participate. Select this convention explicitly in the public API before the first upload.

| Operation and caller | Input | Output |
| --- | --- | --- |
| `HEAD /files/{hash}/content` • uploader | Computed hash | 200 for available verified bytes, `Content-Length` and strong ETag containing the hash. 404 unknown, 503 known unavailable. |
| `PUT /files/{hash}/content` • Hangar or Formation | Raw streamed bytes, optional Content-Length, Content-Type hint. Resource key is the claimed hash. | 201 on first publication, 200 if already available. `{hash,algorithm,bytes,availability}`. Reject bytes received with a mismatched digest (422). Immutable PUT is naturally idempotent. |
| `GET /files` • clients | `hash_prefix,name,media_type,availability,stored_from,stored_until,sort`, page controls. Sort values `first_stored_at,-first_stored_at,bytes,-bytes`. | Page of `{hash,display_name,alias_count,media_type,bytes,first_stored_at,availability}`. Use hash as display fallback. Empty aliases still produce a row. |
| `GET /files/{hash}` • clients/services | Optional `filename` from an attachment | List item plus `algorithm,display_context,preview:{kinds,max_bytes,max_pixels,state}`. Display context affects this response only. |
| `GET /files/{hash}/names` • clients | Page controls | Page of distinct `{filename}` ordered by filename. Preserve case and original spelling. |
| `GET /files/{hash}/preview` • clients | Optional `kind=text\|raster` | JSON `{kind,state,media_type,truncated,encoding,text?,width?,height?,data_base64?,limits:{bytes,pixels}}`. Return a bounded re-encoded PNG for a raster. Return `kind:metadata` with reason in `state` for unsupported, oversized or invalid content. |
| `GET /files/{hash}/content` • clients/services | Optional `filename` | Stream full original with Content-Length, Content-Type, ETag, `X-Content-Hash`, `X-Hash-Algorithm: sha256` and sanitized attachment Content-Disposition. Unknown is 404, known unavailable is 503. |
| `GET /config`, `PATCH /config`, `GET /commander` | Common payloads | Publish read-only backend kind and editable preview limit with its units/bounds. Metrics are `object_count,logical_bytes,available_originals`. Daily metric is `new_objects` by first publication day. |

An attachment reference for the three bytes `abc` is:

```json
{"hash":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","filename":"sample.txt"}
```

## Storage and publication

1. Implement a streaming backend interface for stage, verify, publish-if-absent, read and recover. Start with a directory from TOML. Stage on the same filesystem, compute the digest while writing, check size, flush, and publish atomically without overwriting an existing immutable object. For S3, stage the upload to a private key and use a conditional publish or a serialized per-hash finalization. Verify the SHA-256 independently of storage-provider ETags. Strip path components from suggested download names. Derive internal paths from validated hashes only.
2. Give `file_store.stored_file` a UUIDv7 key, a unique hash, algorithm, byte size, detected media type, opaque backend locator, first-stored time and availability. Publish the verified bytes before committing an available row. A crash between these steps may leave an unreferenced object. Reconcile it on retry by verifying the bytes at the hash. A crash during staging leaves a cleanup candidate. Keep derivative readiness separate from original availability. Verify availability before allowing a new attachment reference.
3. The uploading service computes and checks the hash first, then uploads only on a miss. After successful publication it commits the ordered reference in its own record. A failed Task append may leave a valid unreferenced object, which remains browsable. Reusing a hash through HEAD still creates the new reference with its own filename.
4. Build File Store’s alias projection from committed Hangar and Formation attachment records. Each owner publishes a read-only SQL view with stable source reference ID, hash and original name. File Store backfills and reconciles into `attachment_alias` keyed by owner and reference ID. Repeated scans or out-of-order commits cannot lose names. Index hash/name and normalized filename for lookup. Choose the alphabetically first known alias for a stable default. Count distinct names separately from distinct content.
5. Stream originals with bounded buffers and close handles on client disconnect. Read only the configured limit for text previews plus one byte to detect truncation. Report invalid encoding explicitly. Inspect image dimensions and limit decoded pixels and output bytes before returning a validated derivative. Active documents and other formats return metadata. Preview failure leaves original availability intact.
6. Index `(first_stored_at,hash)` and `(bytes,hash)`. Calculate logical bytes once per original, including temporarily unavailable objects. Count measured empty days as zero.

## Acceptance

Exercise a disk deployment and an S3-compatible test backend. Race two uploads of identical bytes with different names. Interrupt a new upload and prove no reference can resolve prematurely. Upload a mismatched digest, retry a completed PUT, and backfill aliases after an owner update was missed. Check an unavailable object and an unreferenced one through catalog, detail and Commander. Check CLI download integrity/length, rejected active previews, oversized raster dimensions, byte-capped text and response headers through the real HTTP listener.
