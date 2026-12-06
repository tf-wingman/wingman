# Wingman web clients

Use the Node.js LTS selected by `.nvmrc`.

```sh
npm ci
npm run typecheck
npm run lint
npm run build --workspace @wingman/file-store-web
```

File Store produces an independent static bundle in `apps/file-store/dist`.
Set `window.WINGMAN_CONFIG.apiBase` in its `config.js` to the full File Store
HTTPS API base, including a deployment prefix. The Commander can also connect
through the connection form. Their saved endpoint takes precedence locally.
Keep credentials outside this public configuration.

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
