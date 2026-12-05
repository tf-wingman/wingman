# Implement wingman-file-store

Use the [File Store terminal contract](../CLI_SPECS/FILE_STORE.md) and [File Store web fixtures](FILE_STORE_WEB.md). The installed binary requires the File Store HTTPS endpoint.

1. **Browse.** Mount file list, filters, aliases and metadata in the terminal shell. Start with an alias collision and an object without aliases. Page, sort and open the same hash with keyboard and mouse. Test a remote endpoint under a path prefix and a wrong-service URL.
2. **Read.** Load bounded text into the inspector. Render untrusted escape characters inertly, preserve visible truncation and suppress a superseded preview response after selection changes. Verify image and binary indicators with 16 colors and no mouse.
3. **Download.** Implement destination selection, streaming hash check, atomic publication, progress and cancel. Use a transfer larger than the process's buffer budget. Interrupt it, simulate a hash mismatch, and create a destination collision immediately before publication. Verify an existing file survives and temporary bytes are cleaned up. Verify a successful transfer byte-for-byte.
4. **Config, Commander and release.** Wire the remote preview cap and independent local connection settings. Display the same aggregate values as the web fixture. Run the [common terminal release checks](INDEX.md) during a slow transfer, including navigating the catalog, resizing in tmux and quitting with a transfer in progress.
