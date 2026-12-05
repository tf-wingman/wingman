# Implement wingman-hangar

Use the [Hangar terminal contract](../CLI_SPECS/HANGAR.md), [shared shell](../CLI_SPECS/INDEX.md) and the same backend fixtures as [Hangar web](HANGAR_WEB.md).

1. **Connect and navigate.** Package the binary with profile resolution, HTTPS identity/version handshake and terminal restoration. Deliver Nodes → Instances → Conversation as the first read path. Test both input methods with an unreachable Secondary, an idle instance and an endpoint accidentally pointing to Formation.
2. **Inspect large transcripts.** Implement result anchors, before/after paging and explicit jump to latest. Keep list and reader anchors through narrow/wide resizing. Push a new entry while the pointer is down and verify release cannot activate a different record. Feed control characters and wide characters through the reader.
3. **Manage the cluster.** Reuse the SSH probe/confirm and custom catalog commands from the web contract. Exercise Add, Clone, Edit and Remove for both catalogs with keyboard-only and mouse-only navigation (typing field values as needed). Retry a timed-out add with the same key. Check protected built-ins, active references and conflict recovery.
4. **Config, Commander and packaging.** Add the targeted config draft and readback, token sparkline and measured coverage. Test switching profiles with a dirty node form. Use the [common terminal release checks](INDEX.md) against a real remote Hangar, including exit/interrupt restoration with a dialog open.
