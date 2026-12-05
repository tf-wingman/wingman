# Wingman

Wingman runs configurable agents through coding CLIs and connects them to
communication platforms. The monorepo currently contains the backend and its
directives.

- [Wingman specification](DIRECTIVES/SPECS/WINGMAN.md)
- [Formation task lifecycle](DIRECTIVES/SPECS/FORMATION_TASK_LIFECYCLE.md)
- [Open design drafts](DIRECTIVES/DRAFTS/README.md)

## Run the backend locally

From this checkout, use uv with Python 3.15.

```sh
cp backend/config/example.toml backend/config/local.toml
uv sync --project backend --locked
uv run --project backend --locked python -m wingman --config backend/config/local.toml
```

The example listens on the loopback interface. Open
http://127.0.0.1:57261/health to check it. The backend resolves relative storage
paths from the configuration file.

```sh
uv run --project backend --locked pytest backend/tests
```
