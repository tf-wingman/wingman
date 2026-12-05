# Implement File Store web

Deliver the [File Store webapp](../FE_SPECS/FILE_STORE.md) as a standalone static bundle. Use the [File Store API and data requirements](../NOTES/BE_4_FE.md#file-store) and [common release checks](INDEX.md).

1. **Catalog.** Build a paged table and addressable hash inspector. Feed it two names for one hash, one name shared by two hashes, an object without an alias, and an unavailable original. Test alias search, hash prefix, time/availability filters and both sort orders across page boundaries.
2. **Preview.** Attach the bounded preview endpoint to the inspector. Test escaped active content, valid text, a truncated excerpt, a validated raster and a large or unsupported binary. Change selection during a slow preview and verify the old response cannot replace the new object's detail.
3. **Download.** Wire a user-triggered transfer of original bytes with a safe suggested name. Follow an attachment deep link with its own filename. Check downloaded hashes for both aliases, a match after preview truncation and a clear recovery path after an unavailable read. Inspect UI and network traffic for read-only file access.
4. **Config, Commander and release.** Change the preview cap in an isolated deployment, reload and exercise a preview that crosses the new limit. Check summary counts against distinct catalog hashes and exact bytes, including an unreferenced object. Run common browser checks under a path prefix from another node with an independently configured API base.
