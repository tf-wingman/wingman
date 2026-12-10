# Built-in agent templates

Agent Registry spawns each instance from a template and assigns it exactly one
[group](HANGAR_AGENT_REGISTRY.md#agent-groups). The group defines its responsibility
in the cluster. The template supplies its working instructions and skill setup.
Hangar’s [Agent Harness](HANGAR_AGENT_HARNESS.md) runs turns for every template.

| Group | Built-in template | Scope |
| --- | --- | --- |
| Wingman or Coordinator | [Hangar Administrator](HANGAR_AGENTS_HANGAR_ADMINISTRATOR.md) | Commander requests and administration at cluster or node scope. |
| Project Manager | [Project Manager](HANGAR_AGENTS_PROJECT_MANAGER.md) | Project custody, Drone selection, and Task creation. |
| Drone | [Product Manager](HANGAR_AGENTS_PRODUCT_MANAGER.md) | Product, market, and user research. |
| Drone | [Engineering Manager](HANGAR_AGENTS_ENGINEERING_MANAGER.md) | Engineering research and design trade-offs. |
| Drone | [Legal Reviewer](HANGAR_AGENTS_LEGAL_REVIEWER.md) | Contracts and clauses. |
| Drone | [Accountant](HANGAR_AGENTS_ACCOUNTANT.md) | Books and balances. |
| Drone | [Backend Developer](HANGAR_AGENTS_BACKEND_DEVELOPER.md) | Services, APIs, and databases. |
| Drone | [Frontend Developer](HANGAR_AGENTS_FRONTEND_DEVELOPER.md) | User interfaces and interaction. |
| Drone | [Fullstack Developer](HANGAR_AGENTS_FULLSTACK_DEVELOPER.md) | Features spanning frontend and backend. |
| Drone | [QA](HANGAR_AGENTS_QA.md) | Test coverage, execution, and findings. |
| Drone | [Bug Squasher](HANGAR_AGENTS_BUG_SQUASHER.md) | Defect diagnosis and correction. |

A Drone’s template describes its expertise. Its assigned Task role determines
what it does during a turn. All Drone templates follow the
[Formation Task lifecycle](FORMATION_TASK_LIFECYCLE.md).

Each template lists optional skills with their source and setup command.
Choose the skills relevant to the project when configuring the coding tool.

## Runtime defaults

All built-in templates use OpenCode by default. For a new direct coding
instance, the Commander can select a compatible Codex profile with the same
role template. The coding tool is bound when the instance is created. Model
and reasoning settings can change on an idle instance through Hangar.

| Template or group | Default model | Default reasoning effort |
| --- | --- | --- |
| Hangar Administrator (Wingman and Coordinator) | GPT-6.2 Sol | Medium |
| Project Manager | GPT-6.2 Sol | Medium |
| Product Manager, Engineering Manager, Legal Reviewer, Accountant | GPT-6.2 Sol | High |
| Backend Developer, Frontend Developer, Fullstack Developer, QA, Bug Squasher | GPT-6.1 Sol | Medium |
