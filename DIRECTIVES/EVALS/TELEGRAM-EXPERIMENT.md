# Live two-product experiment — November 5, 2026

## Control boundary

Wingman runs as io.wingman.newman on the Mac. Product direction is sent exclusively from
the authorized account in the native Telegram application to the verified bot profile. The development agent is acting as the human tester, not Butler. It does not
write generated product source/directives/tickets or send direct agent messages.

## Observations

1. Through Telegram, requested two distinct products in parallel: new-build mortgage LOS
   supporting conventional and Islamic lending; analytics similar to Redash. Asked the team
   to clarify requirements before finalizing scope. The native app visibly showed the sent message.
2. Durable inbound job recorded by the production poller. Butler used the real wm_telegram
   tool to acknowledge the request and wm_message to forward the full request/chat to ProjectMaster.
3. ProjectMaster registered `mortgage-los` and `sql-analytics`, each with separate ProductMaster
   and TechMaster identities and persistent initial directives. Both ProductMaster turns ran in parallel.
4. Butler combined the two creation notifications into one Telegram update. It did not create
   either product scope itself. Registry inspection found no tool/provider errors at this stage.
5. Both ProductMasters began real discovery. LOS commentary distinguished completed versus
   under-construction homes, jurisdiction and Islamic contract types. Analytics commentary identified
   data sources, query/visualization/dashboard flow, refresh scheduling, permissions and alerts.
6. Analytics asked eight grouped questions (Q-baa461e87cd4); LOS asked nine
   (Q-c02501bf2115). Both were delivered in the native Telegram conversation. Answers were
   typed/sent there, persisted by Butler and delivered back to the correct ProductMaster.
   Analytics selected SQLite+CSV, SQL-first read-only execution, table/line/bar/KPI dashboards,
   local roles, manual refresh/export and explicit scale/acceptance. LOS selected a single
   Malaysian-lender simulation, completed developer homes, staff workflows, conventional
   amortization and illustrative diminishing Musharaka, human approval, maker/checker,
   document checks, offers, closing simulation, audit and negative-path acceptance.
7. The human asked that both products remain independently runnable side by side. Butler
   relayed the requirement to ProjectMaster, who coordinated separate port ranges through
   Room1. ProjectMaster attempted to write a project directive, received role rejection,
   and explicitly corrected its earlier claim that the write succeeded. It delegated
   persistence to the ProductMasters. This was agent self-correction, without developer steering.
8. ProductMaster and TechMaster in analytics clarified CSV type handling and expiring export
   results directly in Room2, updating their decision/spec/harness records without another
   human question. TechMaster created backend, frontend and TestMaster tickets and dispatched
   independent implementation work in parallel. LOS finished its scope/calculation examples
   and 18 acceptance checks, then started TechMaster planning.
9. Sent an actual Telegram follow-up asking for both existing projects' progress and continued
   parallel work. Butler reported accurate phases and explicitly said neither product had
   passed acceptance. Project count stayed at two; no duplicate project was registered.
10. Both projects entered building with independent BackendCoder and FrontendCoder agents,
    plus separate TestMaster identities. Six durable inbox executions overlapped at peak, matching
    the configured cap. Each acceptance ticket remained todo while its TestMaster prepared
    read-only prerequisites; implementation dependencies were not bypassed.
11. The periodic supervisor actually woke ProjectMaster for older analytics tickets, inspected
    current worker progress, concluded they were active rather than blocked, and ended its
    audit turn without unnecessary escalation. This verifies a real wake/check/close cycle.
12. Both generated web interfaces became reachable: Meridian at port 4810 and Fieldnote at
    port 4820. The development agent opened their login screens read-only. Analytics review
    found static evidence files reachable from the web root, returned the backend ticket for
    correction, then accepted it after regression verification. Frontend was subsequently
    accepted and the independent TestMaster ticket entered in_progress.
13. LOS review reproduced a catalogue-change defect affecting saved case property snapshots.
    It returned the backend ticket to its worker, which added regression tests and verified
    the correction in an isolated running process. Deployment/review remained with Wingman.
14. All four implementation tickets were accepted and both independent TestMasters ran against
    real services. Analytics A01–A13 passed, including an independently encoded 100,000-row
    oracle, browser author/viewer/admin flows, CSV downloads, deadlines/capacity and restart.
    LOS independently matched schedule rows with a Decimal oracle, exercised fresh conventional
    and Islamic browser workflows, role/validation/race/revision cases and isolated restart.
    A suspected decision-history defect was investigated and correctly classified as preserved
    historical decisions plus invalidation metadata. Shared-pilot/joint restart remained pending.
15. J01 completed with canonical final PASS and its window was formally closed. One fresh
    browser context with both apps verified bilateral logout isolation, real saved workflows,
    analytics stopped while mortgage stayed usable, mortgage stopped while analytics stayed
    usable, then both retained sessions/state/exports after restart. Actual mortgage document
    downloads matched all seven recorded hashes. The controller/context closed and both services
    remained running. Analytics' acceptance ticket was accepted; mortgage attestation/review followed.
16. Development Codex, acting only as the human, signed into both live UIs after J01 closed.
    Fieldnote's seed dashboard refreshed 4/4 widgets, showing $670.00 and seven orders. Meridian
    displayed completed conventional and illustrative Islamic cases, their 240-row schedules,
    immutable accepted offer, maker/checker actors and audit history. Analytics refreshed again
    successfully after the mortgage login. Screenshots saved in runtime/final-*.png.
17. Sent acceptance from the authorized account through native Telegram, requesting final recording/delivery
    on the existing two projects and keeping services running. No product source, directive,
    ticket or direct agent message was edited/injected by development Codex.
18. Registry sign-off completed: both `mortgage-los` and `sql-analytics` are completed;
    all six implementation/acceptance tickets are done. The pilots are local, synthetic-data
    products with their agreed exclusions; no production banking or Redash compatibility claim.
19. Waited for zero active/queued agent jobs and zero pending/sending outbox rows, then applied
    the infrastructure changes with a controlled restart. The first controller restart exposed
    a launchd unload/bootstrap race: it mistook the unloading old job for a loaded replacement.
    Fixed the controller to await disappearance and verify Codex/Telegram readiness. The corrected
    restart passed all ten checks in runtime/restart-verification.json: registry/tickets/thread IDs
    retained, no interrupted jobs, both adapters ready, and both product PIDs unchanged/healthy.
20. After restart, sent a real native Telegram status request. Butler resumed the same persistent
    thread, called wm_status, sent the accurate completed-project reply through wm_telegram,
    and completed its job. The reply was visibly received in the authorized bot conversation.
    All seven final checks passed in runtime/telegram-resume-verification.json. Final UI captures
    include runtime/final-tracker.png, final-analytics.png, final-los.png and final-los-islamic.png.

## Infrastructure changes after activation

- Added a fault-injection test proving that failed inbox insertion rolls back Telegram update,
  account binding and polling-offset advance together. Total focused tests: 14 passing.
- Extended ProjectMaster audit selection to cover silent active agents and unfinished projects
  whose model turns ended without a pending handoff. This changes only infrastructure liveness;
  no product decisions or work were injected. Code takes effect on the next service restart.
- Corrected transient status handling: after the last open question is answered, a future
  reply resumes discovery/planning rather than leaving the tracker labelled awaiting_user.
  The stalled-project audit also recognizes answered-question projects. Existing test now
  verifies the resumed state. No production database/ticket was manually changed.
- Hardened outbound throttling: explicit Telegram 429 rejection retains a pending message and
  respects its retry deadline; transport uncertainty remains non-retrying. Successful sends are
  paced per chat. Added a fault test for rejected/retry/sent transitions. Total tests: 15 passing.
- Owned Codex shutdown now awaits its reader, stderr and tool-response tasks before the database
  closes. A separate ephemeral live transport smoke passed after this cleanup change.
- Reserved one concurrency slot for Butler under background load. A scheduler test fills the
  worker allowance with deliberately blocked jobs and verifies a new human job still starts
  within the overall cap. Current infrastructure suite: 16 passing. All infrastructure fixes
  loaded on the safe post-acceptance restart; no running product agent was interrupted.
- Corrected launchd restart sequencing and added a readiness check to start/restart. Verified
  the actual corrected restart against the live services and unchanged product process IDs.

## Preserved sources

A final SHA-256 comparison of all 1,130 retained baseline files in prototype/research found
zero changes. The secret's mode remains 0600. Receipt: runtime/preservation.json. No optional
Linux SSH host-key verification was bypassed.

## Completion

Both product projects are completed, all six tickets are accepted, and the human testing account
has accepted the agreed local synthetic pilots. Updated Wingman, its Telegram channel and both
products remain running. Persistent thread resume and restart preservation were verified live.
No agreed work or human decision remains pending. Full product evidence/runbooks remain under
each project's DIRECTIVES/ and are accessible from the tracker.
