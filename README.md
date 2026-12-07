# Wingman

Project Wingman is a self-hosted agentic factory for work such as coding,
research, legal review, and financial audit.

## Local quickstart

Requires **uv / Python 3.14+, PostgreSQL 18+, Node.js LTS, mkcert, and authenticated OpenCode**.
First-time, single-node setup: run from this directory in one Bash shell.
Reuse the generated TOML files on later starts.

### 1. Shared setup

```bash
export WM_CONFIG="$HOME/.config/wingman"
export WINGMAN_DATABASE_URL='postgresql://USER:PASSWORD@127.0.0.1/wingman' # edit
mkdir -p "$WM_CONFIG/files"
uv sync --project backend --all-packages
createdb --maintenance-db="${WINGMAN_DATABASE_URL%/wingman}/postgres" wingman # first run only
uv run --project backend --all-packages wingman-db migrate
mkcert -install
mkcert -cert-file "$WM_CONFIG/cert.pem" -key-file "$WM_CONFIG/key.pem" localhost 127.0.0.1
cp "$(mkcert -CAROOT)/rootCA.pem" "$WM_CONFIG/ca.pem"

cat > "$WM_CONFIG/common.toml" <<EOF
database = { dsn_env = "WINGMAN_DATABASE_URL" }
tls = { certificate = "$WM_CONFIG/cert.pem", private_key = "$WM_CONFIG/key.pem", ca_file = "$WM_CONFIG/ca.pem" }
browser_origins = ["http://127.0.0.1:58413", "http://127.0.0.1:58423", "http://127.0.0.1:58424"]
public_web_bases = { file_store = "http://127.0.0.1:58413", hangar = "http://127.0.0.1:58423", formation = "http://127.0.0.1:58424" }
EOF
```

### 2. File Store

```bash
cat > "$WM_CONFIG/file-store.toml" <<EOF
service = "file_store"
deployment_id = "019535d9-3df7-79fb-b466-fa907fa17f90"
deployment_label = "Local File Store"
port = 57412
storage = { directory = "$WM_CONFIG/files" }
EOF
cat "$WM_CONFIG/common.toml" >> "$WM_CONFIG/file-store.toml"
uv run --project backend --all-packages wingman-file-store-server --config "$WM_CONFIG/file-store.toml" &
```

### 3. Formation

```bash
cat > "$WM_CONFIG/formation.toml" <<EOF
service = "formation"
deployment_id = "019535d9-3df7-79fb-b466-fa907fa17f91"
deployment_label = "Local Formation"
port = 57411
file_store_url = "https://127.0.0.1:57412/api/v1"
EOF
cat "$WM_CONFIG/common.toml" >> "$WM_CONFIG/formation.toml"
uv run --project backend --all-packages wingman-formation-server --config "$WM_CONFIG/formation.toml" &
```

### 4. Hangar

```bash
cat > "$WM_CONFIG/hangar.toml" <<EOF
service = "hangar"
deployment_id = "019535d9-3df7-79fb-b466-fa907fa17f92"
deployment_label = "Local Hangar"
port = 57410
node_id = "019535d9-3df7-79fb-b466-fa907fa17f93"
cluster_id = "019535d9-3df7-79fb-b466-fa907fa17f94"
node_role = "main"
ssh_user = "$(id -un)"
ssh_host = "127.0.0.1"
https_base = "https://127.0.0.1:57410/api/v1"
formation_url = "https://127.0.0.1:57411/api/v1"
file_store_url = "https://127.0.0.1:57412/api/v1"
EOF
cat "$WM_CONFIG/common.toml" >> "$WM_CONFIG/hangar.toml"
uv run --project backend --all-packages wingman-hangar-server --config "$WM_CONFIG/hangar.toml" &
```

### 5. Open the webapps

```bash
npm --prefix frontend ci
npm --prefix frontend run dev --workspace @wingman/file-store-web -- --port 58413 &
npm --prefix frontend run dev --workspace @wingman/hangar-web -- --port 58423 &
npm --prefix frontend run dev --workspace @wingman/formation-web -- --port 58424 &
```

Open each webapp and paste its API URL into **Config → API URL → Connect**.

| Service | Webapp | API URL |
| --- | --- | --- |
| File Store | http://127.0.0.1:58413 | https://127.0.0.1:57412/api/v1 |
| Formation | http://127.0.0.1:58424 | https://127.0.0.1:57411/api/v1 |
| Hangar | http://127.0.0.1:58423 | https://127.0.0.1:57410/api/v1 |

Create agents, Projects and Tasks through each API's `/docs` page.
For chat setup see [backend/README.md](backend/README.md); for terminal clients see [cli/README.md](cli/README.md).

- [Wingman specifications](DIRECTIVES/SPECS/INDEX.md)
- [Formation task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md)
