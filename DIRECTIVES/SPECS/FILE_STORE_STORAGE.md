# File Storage

Before uploading a user attachment or an agent output, compute its content
checksum and check whether File Store already stores that hash. On a match, link
the existing file without uploading its bytes again. Otherwise, upload it
and link it once storage succeeds.

Each attachment carries the content hash and its original filename. Identical
bytes share one stored file even when attached under different names. Changed
bytes produce a different hash and a separate immutable file, even under the
same filename. File Store maintains no document versions.

If an Assignee submits a file and then edits its local copy, a Tester on
another node retrieves the bytes the Assignee submitted. An interrupted
upload cannot publish an attachment to a missing file.
