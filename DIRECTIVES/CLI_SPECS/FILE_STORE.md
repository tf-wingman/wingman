# wingman-file-store

Start at Files. Give most columns to the filename, then byte size and availability. Keep the full hash and all aliases in the inspector. The [web catalog](../FE_SPECS/FILE_STORE.md) defines identity and search. The [shared shell](INDEX.md) supplies connection and controls.

| Surface | Terminal workflow |
| --- | --- |
| Files | Filter by hash prefix, alias, type, availability or date. Sort by date/size. Open the selected hash with Enter or a click and return to the same cursor. Include objects with zero aliases. |
| Preview | Show metadata immediately. Request bounded text only on selection, render escaped plain text and mark truncation. For images and binary formats show type, size and availability with Download. When configured, offer the file's web detail URL for the richer preview. |
| Download | Select Download, choose a local destination and start transfer. Use the active alias or hash as a sanitized basename. Show bytes transferred and a cancel action. Keep navigation responsive while downloading. |
| Config | Review and apply the remote preview-limit change. Distinguish remote settings from the local download destination. |
| Commander | Show distinct objects, logical bytes and available originals. A compact bar strip shows newly stored hashes by day, with numeric values accessible on selection. |

Stream to an exclusively created temporary file beside the destination. Verify algorithm/hash and size before publishing the completed file. Preserve existing destinations by default, offering a different name or explicit replacement. Recheck collisions at publication. Cancel, integrity failure or disconnect cleans up the partial transfer and preserves existing bytes. Keep file actions limited to viewing and downloading.
