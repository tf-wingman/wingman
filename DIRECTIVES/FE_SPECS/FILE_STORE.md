# File Store webapp

Open `/files` to browse every stored object, including an object with no known attachment name. Use one row per content hash. Show a representative filename when known, other-name count, media type, byte size, first stored time and availability. Identical bytes under two names produce one row with two aliases. A reused filename with different bytes produces two rows. [File Storage](../SPECS/FILE_STORE_STORAGE.md)

| Journey | Behavior |
| --- | --- |
| Find | Search by original filename or hash prefix. Filter by media type, availability and stored time. Sort by date or size with a stable hash tie-break. Preserve the search while paging. |
| Inspect | Select a row or open `/files/:hash`. Show the full copyable hash, every known original filename, exact byte count and retrieval state. A small preview sits beside metadata on desktop and below it on mobile. |
| View | Render a bounded plain-text excerpt or a service-validated, bounded raster image. When the selected hash changes, clear the previous preview and ignore late content or errors from the previous selection. Escape text. Show truncation and encoding failures explicitly. Other formats, active content and oversized previews retain metadata and Download. |
| Download | Stream the complete original bytes. Use the selected attachment's filename when opened from a reference, otherwise the selected alias or hash. Sanitize the local filename. Report unavailability and offer Retry when retrieval fails. |

File operations are read-only throughout. Browse, view and download are the complete file action set. An unavailable original can still have catalog metadata. A preview failure leaves original download available whenever the original is retrievable.

## Config and Commander

Use the [common Config workflow](INDEX.md) for preview byte limits and other exposed File Store settings. Show the configured storage backend and any restart state. Commander shows distinct objects, total logical bytes across those objects, and available originals. The seven-day strip counts new distinct objects by first stored date. All metrics refer to this File Store.
