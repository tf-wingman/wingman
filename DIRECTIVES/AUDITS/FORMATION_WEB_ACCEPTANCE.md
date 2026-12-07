# Formation web acceptance

Final qualification passed, 2026-12-07: all 45 browser checks, including the
six-theme Config review captures, plus the actual-service/Buran checkpoint and
final optimized six-client deployment. Same-snapshot web/CLI comparison and
Config conflict/readback passed. See [final acceptance](FINAL_ACCEPTANCE.md)
for the evidence and qualification boundaries. Earlier checkpoints remain below.

| Plan item | Current evidence | Final disposition |
| --- | --- | --- |
| Projects and board | Project search, detail, workspace/resources, Project Manager and Task counts. Six lanes contain all 13 lifecycle statuses. Independent lane totals and pages use one snapshot. Combined participant/role/node filters match one assignment. Historical unknown host, one agent holding three worker roles, All projects, deep-link reload/Back, mobile lane selection, retained failed-refresh data and selected-card lane movement pass browser checks. Expired snapshots refresh all lane cursors together while retaining the selected Task. Live Project and Done board reads, keyboard-only navigation and bounded paging across 10,000 fixture Tasks pass. | Passed in final deployment. |
| Task detail | Original/effective payload, immutable assignments, exact status and saved phase. Ordered history pages are pinned to the displayed entry sequence. Two review/fix rounds, exact submission and finding references, preserved corrections, revision selection/reload, separate stop request/confirmation/cutoff and no later confirmation or successor in an earlier revision all pass. A UUID link finds an entry outside the loaded history page. Live file download and Conversation entry/reload pass, and the local history survives shutting down both external webapps. Keyboard-only revision selection passes at both widths. | Passed in final validation. |
| Reports | Daily Done bars, pause-inclusive median elapsed time, independent current-status counts, matching tables and snapshot-preserving board links pass. The two-Task Done cohort has one- and three-hour elapsed durations, producing a two-hour median. Failed is excluded. A midnight UTC completion stays in the next day's bucket in a browser set to Los Angeles. Empty ranges show no median; assignment filters, reload, failed-refresh retention and expired-snapshot recovery pass. All six themes pass accessibility at wide and narrow widths. Live Report and Commander agree at one snapshot; a daily link opens the real Done Task. Keyboard-only drill-down passes. | Passed, including same-snapshot web/CLI comparison. |
| Config, Commander and delivery | Formation-targeted dispatch settings retain conflicting drafts and replay the exact command after a lost response. Accepted updates remain locked until the target, revision and saved values are confirmed; readback retries issue no additional PATCH. Commander totals and its daily drill-downs match the same unfiltered Report snapshot. Config review and Commander pass six-theme accessibility checks. Real HTTPS Config conflict, effective readback and restoration pass with Formation web alone. | Passed in final validation. |

Forty-four Formation checks passed: forty-two browser journeys with system
Chromium and two isolated Config readback checks. The browser coverage comprises
twenty-four functional and eighteen theme/accessibility journeys. They use a separate HTTPS API
fixture and the built Formation bundle at
http://127.0.0.1:58424/formation-console/.
The fixture includes 69 Tasks and two Projects; Queue has 56 Tasks but loads
25 per page. The cursor checks reject mismatched filters or snapshots. Browsing
Projects, Board and Task history/revisions issued only GET requests. No live
Formation proof is claimed by those fixtures.

All six themes passed axe checks on Board, Project detail and the narrow current
Task view. The Project inspector's brief entrance animation finishes before
contrast measurement. The narrow Task view also passed with reduced motion and
no page-width overflow. Material Dark Board and narrow Task screenshots were
visually inspected. TypeScript and affected ESLint checks passed.
Reports were also visually inspected at wide and narrow widths. Their chart
link names retain the visible labels for voice and screen-reader use.

Formation operator qualification added thirteen browser checks and two isolated
Config readback checks. It covers stale readback, incorrect saved values, wrong
targets on initial read/acknowledgement/readback, missing revision headers,
pending application, lost acknowledgement, failed readback and a newer revision
superseding the requested values. Structured Config comparison preserves value
types and array order while accepting different object-key order. Saved settings
awaiting restart are distinguished from effective settings.

The first stale-readback check exposed a shared editor defect: an accepted write
cleared its draft and unlocked navigation before readback confirmation. The
editor now retains that command and target until confirmation. Eight Hangar
Config browser regressions and three File Store Config checks against its real
HTTPS service passed after the correction.

Commander accessibility initially failed because linked activity bars replaced
their visible count/date labels with a different accessible name. The links now
retain their visible text and append the exact date and metric for screen readers.
All six Formation themes, six Hangar Commander checks and the live File Store
Commander drill-down check passed. Material Dark Config review and narrow
Commander screenshots were visually inspected. Formation's operator fixtures
remain synthetic; they do not close its live-service qualification.

The combined run exposed a test synchronization error in Report recovery: the
failure was injected before the filtered baseline finished loading. The test now
waits for that successful response before failing Refresh. The corrected recovery
journey passed three consecutive runs before the complete Formation suite.

The real backend Board, Task catalog and Report regression files passed seven
checks. The first run exposed equivalent UTC instants serialized as `Z` by
Reports and `+00:00` by Board. Board and Task pages now pass through their
declared response models, giving matching snapshot timestamp strings without
weakening the existing test. No schema change was needed.

History coverage includes a 72-entry Task loaded in pages of 50 and 22. Paging
pins the inclusive Task revision in the URL. An explicit linked-entry lookup
uses pages of at most 100 and retains only one scanned page; it does not fetch
an entire lifetime history into the UI. Each work event retains its actor and
role when one agent is both Tester and Fixer. A correction and its preserved
source were captured and visually inspected together.

The cross-app integration exposed a UUID/sequence mismatch: Formation's stored
Conversation reference contains an entry UUID, while Hangar previously accepted
only a sequence anchor. Hangar now also accepts `around_entry_id` and its web
route accepts `?entry=<UUID>`. Three targeted backend Conversation checks and
all eleven Conversation browser checks passed, including UUID reload, existing
numeric anchors and invalid mixed-anchor rejection. The live journey described
below now also proves the stored UUID link against the actual Hangar webapp.

Live qualification passed against backend package `0.1.0`, API major `1`, with
Formation web served at https://127.0.0.1:58441/formation-console/ and its API at
https://127.0.0.1:33117/formation/api/v1.
The owned Task `01a24d66-bd17-7c85-9391-b18a1e81be15` completed six real OpenCode
turns through two testing/fixing rounds and Done. The browser displayed all
thirteen ordered lifecycle entries and reloaded revision five. Its Report and
Commander agreed at one snapshot; a Done-day drill-down returned that exact Task.

With Formation web alone, a concurrent Config write produced a conflict without
losing the draft. Applying and restoring dispatch concurrency read effective
revisions three and four. Browsing issued GET requests only; the explicit Config
actions issued PATCH requests only to Formation Config.

The other two independent web bundles were then started on separate HTTPS
origins. A Task attachment opened File Store and downloaded eight bytes exactly
equal to `VALUE=1` plus a newline, with SHA-256
`ddced955472eca8cf0eea19edf798c43514e97feae458369b17732a4a6453e4b`.
The Done entry opened and highlighted its exact Hangar Conversation output,
including after reload. After shutting down both external webapps, failed links
left all thirteen local Task entries and their file references readable.
Reports and file-detail screenshots were visually inspected.

Artifacts are retained under
`/srv/build/wingman-implementation/formation-web-live-zglqy6vl/`, including
`qualification.json`, per-phase browser traces and screenshots. The first attempt
passed Formation's own reads and Config but failed on an ambiguous test selector
matching both file detail and its loading placeholder. The corrected exact
selector passed the complete journey. The database, services and owned coding
threads were cleaned up after each attempt. These are two host/workspace
namespaces on one physical machine; physical remote-browser proof is separate.

The keyboard journeys use Tab, Shift-Tab, Enter, Escape and text entry from
Project search through board cards, Task revision, Report drill-down and Config
review at 1440px and 390px. A shared Dialog correction explicitly wraps focus
between the first and last visible enabled controls and restores the invoking
button after Escape. Hangar's Material Dark Config and File Store's Material Dark
catalog/Config/detail regression journeys also passed.

The scale fixture holds 10,000 Tasks, including 9,987 in Queue. Eight successive
pages retain one snapshot and at most twenty-five Queue cards in the DOM, with
unique IDs across all visible lanes. Filtering removes old cursors and finds the
two Done Tasks. This is browser paging qualification with synthetic API data;
the live reviewed Task is a separate real-service proof.

Run `npm run test:formation` from `frontend/`. The dedicated Playwright config
builds and serves only Formation. Screenshots and traces are under the ignored
`frontend/test-results/formation/`; fixture source is
`frontend/tests/formation/fixture.ts` with serial histories in `history-fixture.ts`.
All three browser configurations now keep separate artifact directories. Test
collection confirmed 24 File Store, 62 Hangar and 14 Formation checks with no
Formation tests collected by File Store's broad root directory. Those collection
counts do not claim a new execution of all suites.
After that configuration change, all fourteen Formation checks passed again.
Workspace TypeScript, full ESLint and independent builds of all three webapps
also passed.

Physical remote-browser qualification also passed on Buran
(`adjutant@10.10.1.22`, macOS), using its installed Google Chrome and user-managed
Node 26.13.0. Only Formation web was available during that journey. Its browser
read the Project, board and all thirteen Task entries, reloaded revision five,
followed a daily Report bucket and compared Commander with the same snapshot.
The browser displayed the full API endpoint and accepted Formation API major one.
A real competing Config update preserved the draft; applying and restoring it
confirmed revisions six and seven. The original setting was restored.

The browser and Node requests retained HTTPS through loopback-only SSH reverse
forwards. Curl verified the generated cluster CA before the browser started;
Chromium's test-certificate pin was scoped to this run. This is a browser on a
second physical computer, with the services and two Hangar namespaces still on
one computer. It does not claim two physically deployed Hangar runtimes or a
direct LAN exposure without the tunnel. Browser contexts and forwards closed,
and the local service database/process/thread cleanup completed.

The complete local-plus-remote evidence is
`/srv/build/wingman-implementation/formation-web-live-3ie3i5xc/qualification.json`.
Its `remote/` directory contains the copied browser JSON, trace and screenshot;
the original public-certificate/test artifacts remain in Buran's owned temporary
directory `/tmp/wingman-formation-web.qvD15v`. The same-snapshot web/CLI comparison
and actual web-vs-CLI Config conflict subsequently passed in the
[Formation CLI actual-service checkpoint](FORMATION_CLI_ACCEPTANCE.md).
Final six-client and clean-deployment validation remain open.
