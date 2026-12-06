# Formation web acceptance

Stage 10 web remains in progress, 2026-12-07. This record follows
`DIRECTIVES/PLANS/FORMATION_WEB.md`; it does not close that plan or the full goal.
Hangar web and CLI passed their preceding checkpoints.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Projects and board | Project search, detail, workspace/resources, Project Manager and Task counts. Six lanes contain all 13 lifecycle statuses. Independent lane totals and pages use one snapshot. Combined participant/role/node filters match one assignment. Historical unknown host, one agent holding three worker roles, All projects, deep-link reload/Back, mobile lane selection, retained failed-refresh data and selected-card lane movement pass browser checks. Expired snapshots refresh all lane cursors together while retaining the selected Task. | Live Formation integration; scale and full keyboard qualification. |
| Task detail | Original/effective payload, immutable assignments, exact status and saved phase. Ordered history pages are pinned to the displayed entry sequence. Two review/fix rounds, exact submission and finding references, preserved corrections, revision selection/reload, separate stop request/confirmation/cutoff and no later confirmation or successor in an earlier revision all pass. A UUID link finds an entry outside the loaded history page. Optional File Store/Conversation links preserve the local record when the other webapps are offline. | Live Formation history and actual cross-webapp integration; broader error/recovery and keyboard qualification. |
| Reports | Daily Done bars, pause-inclusive median elapsed time, independent current-status counts, matching tables and snapshot-preserving board links pass. The two-Task Done cohort has one- and three-hour elapsed durations, producing a two-hour median. Failed is excluded. A midnight UTC completion stays in the next day's bucket in a browser set to Los Angeles. Empty ranges show no median; assignment filters, reload, failed-refresh retention and expired-snapshot recovery pass. All six themes pass accessibility at wide and narrow widths. | Live Formation API and cross-client totals; remaining scale/keyboard release checks. |
| Config, Commander and delivery | Formation-targeted dispatch settings retain conflicting drafts and replay the exact command after a lost response. Accepted updates remain locked until the target, revision and saved values are confirmed; readback retries issue no additional PATCH. Commander totals and its daily drill-downs match the same unfiltered Report snapshot. Config review and Commander pass six-theme accessibility checks. | Real HTTPS Formation service and different-computer deployment. |

Forty-one Formation checks passed: thirty-nine browser journeys with system
Chromium and two isolated Config readback checks. The browser coverage comprises
twenty-one functional and eighteen theme/accessibility journeys. They use a separate HTTPS API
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
numeric anchors and invalid mixed-anchor rejection. This is covered behavior,
not a claim that the full live cross-app journey has run yet.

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
