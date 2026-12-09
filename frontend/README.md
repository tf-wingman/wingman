# Wingman web clients

Use the Node.js LTS selected by `.nvmrc`.

```sh
npm ci
npm run typecheck
npm run lint
npm run build --workspace @wingman/file-store-web
npm run build --workspace @wingman/hangar-web
npm run build --workspace @wingman/formation-web
npm run build --workspace @wingman/coding-web
```

File Store produces an independent static bundle in `apps/file-store/dist`.
Set `window.WINGMAN_CONFIG.apiBase` in its `config.js` to the full File Store
HTTPS API base, including a deployment prefix. The Commander can also connect
through the connection form. Their saved endpoint takes precedence locally.
Keep credentials outside this public configuration.

To connect to a backend started with `--allow-insecure-http`, explicitly opt in
through the deployed runtime `config.js`:

```js
window.WINGMAN_CONFIG = {
  apiBase: "http://host:57412/api/v1",
  allowInsecureHttp: true,
};
```

Otherwise HTTP endpoints are rejected. Changing this runtime file needs no
rebuild. A previously saved API URL still takes precedence; update it in the
connection form after changing the deployment endpoint. Run the isolated
browser transport checks with `npx playwright test --config=playwright.transport.config.ts`.

Build for a public URL prefix when deploying beneath an existing host.

```sh
WINGMAN_WEB_BASE=/files/ npm run build --workspace @wingman/file-store-web
npm run preview --workspace @wingman/file-store-web -- --port 58413 --base=/files/
```

Configure the static host to return that bundle's `index.html` for its client
routes. Serve HTTPS with the cluster trust chain. For a separate API origin,
include the web origin in the service's `browser_origins`. Each client uses
its own API and runs with the other clients offline.

The browser acceptance suite starts a disposable File Store, a built bundle
under `/console/`, and 10,006 catalog records. Supply an isolated PostgreSQL
server with permission to create databases.

```sh
WINGMAN_TEST_DATABASE_URL='postgresql://test-admin@localhost/postgres' npm test
```

The suite uses system Chromium and pins its generated test certificate's public
key for browser HTTPS requests. The test proxy used to inject a lost response
accepts that local certificate. Test certificates, keys, files, and databases
stay outside the checkout. Each test service database is dropped on shutdown.
Screenshots and failure traces are written to the ignored `test-results` directory.

Hangar has its own bundle in `apps/hangar/dist`, runtime `config.js`, endpoint
preference and theme preference. It provides node and instance inspection,
verified membership changes, custom group and harness catalogs, Conversation
search and transcript paging, node-targeted Config with handle drift, and
Commander token totals with independent measurement coverage.

`npm test` runs the File Store suite, Hangar's fixtures, then Formation's fixtures.
Use `npm run test:file-store` or `npm run test:hangar` to run one client alone.
Hangar's fixtures cover 60 nodes, offline/ended instances, membership and catalog
conflicts, exact-command retries, transcript anchors, incoming entries, Config
targets and telemetry. The six-theme journeys include wide and narrow forms,
details and operator pages. These API fixtures remain distinct from live proof.

`npm run test:hangar:live` uses the same isolated PostgreSQL server selection.
It needs Linux user/mount/hostname namespaces, OpenSSH, and installed, authenticated
OpenCode and Codex. It starts two real Hangar processes and SSH identities in
separate host/workspace namespaces on one physical machine, plus Formation,
File Store and a separate HTTPS static origin under `/hangar-console/`.
The browser admits a Secondary, edits catalogs, searches real Task outputs,
changes that node's Config, checks reported usage, then retires its membership
and opens historical records. Model turns use GPT 6.1 Terra at low effort.
Disposable databases, processes and owned coding threads are cleaned up.
Evidence stays under `/srv/build/wingman-implementation/hangar-web-live-*`.
This local namespace proof does not claim a deployment across physical computers.

Formation's independent bundle is `apps/formation/dist`, with its own runtime
`config.js`, endpoint and theme preferences. `npm run test:formation` currently
checks the six-lane board, snapshot paging, combined assignment filters,
project browsing, immutable Task history/revisions, completion Reports,
Formation-targeted Config recovery, Commander drill-downs and six-theme accessibility.
History retains exact handoff references, corrections and separate stop evidence.
Keyboard journeys cover Project search through Task revision, Report drill-down
and modal focus at wide and narrow widths. The scale fixture pages 10,000 Tasks.
The fixture tests serve only Formation under `/formation-console/`
and do not claim live backend or physical remote-node qualification.

`npm run test:formation:live` starts the three actual services and two isolated
Hangar host/workspace namespaces. OpenCode completes a reviewed Task through
two fix rounds, publishing immutable files. Formation web verifies its history,
reports, Config conflict and restoration while the other webapps are absent.
It then follows the exact File Store download and Hangar Conversation output,
and repeats the local Task read after those webapps shut down. It uses the same
PostgreSQL selection and namespace/OpenCode prerequisites as the Hangar runner.
Artifacts stay under `/srv/build/wingman-implementation/formation-web-live-*`;
the owned database, services and coding threads are cleaned up.

Each client's screenshots and traces stay in its own directory under
`test-results/`, so running another service suite preserves the preceding
service's evidence.

The Coding bundle is `apps/coding/dist`. Set its runtime `config.js` keys
`apiBase` for Hangar, `formationApiBase` for Project and Task operations, and
`fileStoreApiBase` for attachments. Each uses the full HTTPS API base for that
service. Add the Coding origin to `browser_origins` on each service it calls.
Run the Coding browser suite from this directory with
`npx playwright test --config=apps/coding/playwright.config.ts`.

For a physical remote-browser check, the Formation live runner also accepts
`--remote-host USER@HOST --remote-node /path/to/node --remote-browser /path/to/browser`
after `npm run test:formation:live --`. It installs the pinned test driver into a
new remote temporary directory and runs the same Formation-only journey there.
HTTPS uses the run's CA through loopback-only SSH reverse forwards, which close
after the check. Copied remote evidence is retained with the local artifacts.
The remote machine needs SSH access, npm and an installed Chromium-based browser.
