# Formation web acceptance

Stage 10 web remains in progress, 2026-12-07. This record follows
`DIRECTIVES/PLANS/FORMATION_WEB.md`; it does not close that plan or the full goal.
Hangar web and CLI passed their preceding checkpoints.

| Plan item | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Projects and board | Project search, detail, workspace/resources, Project Manager and Task counts. Six lanes contain all 13 lifecycle statuses. Independent lane totals and pages use one snapshot. Combined participant/role/node filters match one assignment. Historical unknown host, one agent holding three worker roles, All projects, deep-link reload/Back, mobile lane selection, retained failed-refresh data and selected-card lane movement pass browser checks. | Live Formation integration; scale and full keyboard qualification; expired snapshot and empty-range checks. |
| Task detail | Current original payload and immutable assignments, exact status and saved phase, related/successor links, optional File Store link and copyable hash. | Ordered paged history, revisions, submission/finding/fix/retest links, corrections, stop evidence, successor inspection and external-link/offline checks. |
| Reports | Not implemented yet. | Daily Done cohort, elapsed median, current status distribution, accessible tables, snapshot drill-downs, UTC boundary and empty cohort. |
| Config, Commander and delivery | Formation independently builds under `/formation-console/` and uses the shared service identity/TLS connection, Config and Commander components. | Formation-specific Config/Commander fixtures, conflicts/readback, totals comparison, real HTTPS service and different-computer deployment. |

The first ten browser checks passed with system Chromium: four functional
journeys and six theme/accessibility journeys. They use a separate HTTPS API
fixture and the built Formation bundle at
http://127.0.0.1:58424/formation-console/.
The fixture includes 68 Tasks and two Projects; Queue has 56 Tasks but loads
25 per page. The cursor checks reject mismatched filters or snapshots. Browsing
Projects, Board and current Task detail issued only GET requests. No live
Formation proof is claimed by those fixtures.

All six themes passed axe checks on Board, Project detail and the narrow current
Task view. The Project inspector's brief entrance animation finishes before
contrast measurement. The narrow Task view also passed with reduced motion and
no page-width overflow. Material Dark Board and narrow Task screenshots were
visually inspected. TypeScript and affected ESLint checks passed.

Run `npm run test:formation` from `frontend/`. The dedicated Playwright config
builds and serves only Formation. Screenshots and traces are under the ignored
`frontend/test-results/`; fixture source is `frontend/tests/formation/fixture.ts`.
