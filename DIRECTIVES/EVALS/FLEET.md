# Fleet and Butler routing verification

- The coordinator and three remote workers were online in the deployed service.
  Each worker logged in through strict pinned SSH under the assigned OS account.
  Both addresses of the dual-address worker reached the same host. The live service
  showed fresh heartbeats from all four Codex transports and an active Telegram poller.
- An isolated reconnect smoke dropped the dual-address worker's original connection,
  reconnected through its alternate address in 3.18 seconds, and ran a remote
  hostname check. No production turns or connections were interrupted.
- The fleet access directive matched on all four hosts. Startup checks the real
  account and workspace boundary. The protected path was not used for verification.
  The existing registry and all 12 original agent thread IDs survived activation.
- The new Telegram operator sent a routine status request to the live bot. It was
  accepted and bound by numeric ID, and Butler's actual delivery succeeded. The
  legacy binding was retired. Tests also reject the old username and a different
  numeric ID using the new username.
- An isolated run used actual Codex on all four machines and a locally captured
  Telegram outbox. The human fixture asked for direct handling in natural language.
  Butler used the routing directive to start four CorporateFixer turns, all of
  which returned privately to Butler. There were no room messages or tickets.
- Tests verify read access to older room history without project mutations,
  delivery-gated ten-minute fallback behavior, deduplication and cancellation of
  stale fallbacks. The send-loop test sends an overdue fallback even while the
  Butler inbox job is still queued. It uses an isolated registry and fake delivery.

Host keys, addresses, runtime receipts, and operator credentials remain local.
