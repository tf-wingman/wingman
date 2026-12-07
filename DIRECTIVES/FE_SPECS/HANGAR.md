# Hangar webapp

Open Nodes to answer “Which host needs attention?” Select a host to see its last observation and instances. From an instance, follow its lifetime Conversation through a prepared prompt, result or error. Every route uses the connected Hangar's cluster view. See the [common shell](INDEX.md) and [Agent Registry](../SPECS/HANGAR_AGENT_REGISTRY.md).

| Route | Work surface | Selection or action |
| --- | --- | --- |
| `/nodes` | Rows keyed by node ID with SSH identity (`username@hostname`), Main/Secondary, reachability, last seen and instance count | Node inspector, Add node, Remove membership |
| `/instances` | All registered instances, including idle instances and those on unreachable nodes. Filter by node, group, template and runtime status | Stable instance ID, host, workspace, connector, model, effort, thread reference and Conversation link |
| `/groups` | Built-in and custom definitions, origin, responsibility and member count | Inspect, Add, Clone, Edit or Remove according to origin and references |
| `/harnesses` | Built-in and custom harness profiles, connector, summary and usage | Inspect, Add, Clone, Edit or Remove under the same catalog rules |
| `/conversations` | Cluster-wide stored Conversations, ordered by latest entry. Filter by agent, node, platform, task, entry kind, date range and keyword | Open the transcript at the matching entry, page older or newer records |

### Node membership

Add accepts SSH identity, port, an operator-configured SSH identity reference and the node's Hangar HTTPS base URL. The connected Hangar performs the SSH preflight on the Commander's behalf. Display the host key fingerprint for first-use confirmation, installed Wingman identity, API compatibility and cluster membership before committing. A missing installation, changed key, mismatched API identity or unreachable runtime yields a specific failure with the draft intact. Recheck on commit. Show success once membership is recorded. Node health then follows timestamped observations.

Remove shows the exact identity, hosted instances and any blocking references. Main is protected. A Secondary with live work or other live registrations must be drained before removal. Include retirement of its idle Coordinator in the confirmation. A successful removal retires membership and preserves inspectable history. Both actions concern already deployed hosts. Runtime status flows over Hangar HTTPS. The browser never opens an SSH connection.

### Catalog rules

Group definitions name a responsibility and its base group, and list compatible templates. A custom definition selects exactly one built-in responsibility and inherits its cardinality and Task-role rules across that entire family. Each instance still has exactly one group. A Drone-derived group cannot confer Coordinator privileges. Creating a definition alone creates no agent.

“Harness” here means a **harness profile** consumed by the [Agent Harness](../SPECS/HANGAR_AGENT_HARNESS.md). Expose a name, description, and dropdowns for coding tool, model and model-specific reasoning effort. Offer OpenCode, Codex, Claude Code and Antigravity from Hangar’s packaged catalog. A profile can be saved before its tool or model is available on a node. Instance creation checks local availability. Name built-in profiles after their agent templates and display the coding tool separately. Show the selected compatible templates and expand the picker on request. Clone copies configuration, with origin and revision visible. The executable harness and connector code stay deployment-owned.

Built-ins open in an inspector with Clone as the primary action. Add starts a custom draft. Clone starts an independent draft with a new name. Save creates a database-backed definition and returns its ID. Custom rows expose Edit and Remove. Validate names and capabilities, report version conflicts, and block removal while a live instance references the definition. Edits apply to future bindings. Historical instances retain the bound definition revision. Removing an unused custom definition retires it from active lists.

### Transcript

Keep list filters when opening `/conversations/:id`. Give the transcript most of the width. Show exact stored text, author, entry time and sequence, kind, platform when applicable, attachment filename/hash and linked Task entry. Preserve distinct repeated messages. Search opens a hit in context and allows reading adjacent entries beyond the filter. Page around an entry anchor. While reading history, incoming entries reveal a “New entries” control and preserve scroll. Include ended instances. Transcript and instance views are read-only.

### Config and Commander

Config identifies the target node and offers service-declared settings such as Commander chat handles and heartbeat reporting interval. A node-scoped edit displays its exact target. Flag drift when per-node handle mappings differ. Commander shows registered agents, reachable nodes, and reported input plus output tokens over seven days with provider coverage. The daily strip follows those reported tokens. A missing provider measurement stays unknown.
