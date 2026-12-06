# Formation web acceptance

Stage 10 web remains in progress, 2026-12-07. This record follows
`DIRECTIVES/PLANS/FORMATION_WEB.md`; it does not close that plan or the full goal.
Hangar web and CLI passed their preceding checkpoints.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Projects and board | Project search, detail, workspace/resources, Project Manager and Task counts. Six lanes contain all 13 lifecycle statuses. Independent lane totals and pages use one snapshot. Combined participant/role/node filters match one assignment. Historical unknown host, one agent holding three worker roles, All projects, deep-link reload/Back, mobile lane selection, retained failed-refresh data and selected-card lane movement pass browser checks. | Live Formation integration; scale and full keyboard qualification; expired snapshot and empty-range checks. |
| Task detail | Original/effective payload, immutable assignments, exact status and saved phase. Ordered history pages are pinned to the displayed entry sequence. Two review/fix rounds, exact submission and finding references, preserved corrections, revision selection/reload, separate stop request/confirmation/cutoff and no later confirmation or successor in an earlier revision all pass. A UUID link finds an entry outside the loaded history page. Optional File Store/Conversation links preserve the local record when the other webapps are offline. | Live Formation history and actual cross-webapp integration; broader error/recovery and keyboard qualification. |
| Reports | Not implemented yet. | Daily Done cohort, elapsed median, current status distribution, accessible tables, snapshot drill-downs, UTC boundary and empty cohort. |
| Config, Commander and delivery | Formation independently builds under `/formation-console/` and uses the shared service identity/TLS connection, Config and Commander components. | Formation-specific Config/Commander fixtures, conflicts/readback, totals comparison, real HTTPS service and different-computer deployment. |

Fourteen browser checks passed with system Chromium: eight functional
journeys and six theme/accessibility journeys. They use a separate HTTPS API
fixture and the built Formation bundle at
http://127.0.0.1:58424/formation-console/.
The fixture includes 68 Tasks and two Projects; Queue has 56 Tasks but loads
25 per page. The cursor checks reject mismatched filters or snapshots. Browsing
Projects, Board and Task history/revisions issued only GET requests. No live
Formation proof is claimed by those fixtures.

All six themes passed axe checks on Board, Project detail and the narrow current
Task view. The Project inspector's brief entrance animation finishes before
contrast measurement. The narrow Task view also passed with reduced motion and
no page-width overflow. Material Dark Board and narrow Task screenshots were
visually inspected. TypeScript and affected ESLint checks passed.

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
