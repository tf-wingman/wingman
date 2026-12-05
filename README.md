# Wingman

Project Wingman is a self-hosted agentic factory for work such as coding,
research, legal review, and financial audit. The monorepo contains the backend
foundation and the specifications for the factory.

- [Wingman specifications](DIRECTIVES/SPECS/INDEX.md)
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
