# Project Wingman specifications

## Project

| Specification | Covers |
| --- | --- |
| [Project overview](PROJECT.md) | Product scope, cluster deployment, Commander responsibilities, and architectural pillars. |
| [Codebase](CODEBASE.md) | Service boundaries, data ownership, and task delivery between services. |
| [Database](DATABASE.md) | Shared PostgreSQL database, service-owned schemas, design conventions, and migrations. |
| [Glossary](GLOSSARY.md) | Product terminology. |

## Services

Each service page indexes its specifications. The `_API.md` files are reserved for API payloads.

| Service | Owns |
| --- | --- |
| [Wingman](WINGMAN.md) | Agent execution, Conversations, chat adapters, and Hive Memory. |
| [Formation](FORMATION.md) | Projects, document libraries, Tasks, scheduling, and dispatch. |
| [Files](FILES.md) | Immutable file storage and retrieval by content hash. |
