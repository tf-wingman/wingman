# Project Wingman specifications

## Project

| Specification | Covers |
| --- | --- |
| [Project overview](PROJECT.md) | Product scope, services, cluster deployment, and Commander responsibilities. |
| [Codebase](CODEBASE.md) | Service boundaries, data ownership, and task delivery between services. |
| [Database](DATABASE.md) | Shared PostgreSQL database, service-owned schemas, design conventions, and migrations. |
| [Glossary](GLOSSARY.md) | Product terminology. |

## Services

Use singular names for services and modules. Each service page describes its modules and indexes its specifications. The `_API.md` files are reserved for API payloads.

| Service | Owns |
| --- | --- |
| [Hangar](HANGAR.md) | Agent execution, conversation history, chat integration, and Shared Memory. |
| [Formation](FORMATION.md) | Projects, document libraries, Tasks, scheduling, and dispatch. |
| [File Store](FILE_STORE.md) | Immutable file storage and retrieval by content hash. |
