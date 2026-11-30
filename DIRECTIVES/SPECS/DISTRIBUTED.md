# Independent Wingman nodes

Every node runs the same service, a local agent runtime, local conversation and
execution journals, and its own configuration. HTTP replaces SSH launchers in
the running system. SSH is only an installation and operations tool.

The example configurations use TCP port 57261 for Wingman and 57262 for the
separate wingman-tasks service. Listen ports must be configured explicitly. Both are in the IANA Dynamic/Private range (49152–65535), which has no
assigned services. These choices avoid registered service defaults, but cannot
guarantee an unused local port: check listeners before deployment. Both ports
are configurable. There is no authentication in this initial trusted-network
deployment.

## Membership and election

Nodes announce their node ID, advertised URL, operating system, architecture,
CPU count, memory, disk space and agent capacity. Network ID, task endpoint, node identities and peer URLs come from the required
shared network configuration file on every node. All local paths are explicitly
configured; missing configuration prevents startup. An empty peer list gives a useful standalone node.

Each node may have a primary URL and a fallback URL. The probe verifies the
same node ID, host name, network ID, and canonical primary URL through either
address. Votes, heartbeats, event sync, chat, and dispatch use the address
found by the latest probe on the sending node. Membership still counts each
node once, so a change of address preserves the membership view when
reachability is maintained.

Each mutually reachable group elects a leader. Nodes vote only for the same
membership view, with a deterministic candidate order, and persist election
terms and votes. A leader needs votes from its whole current view. Membership
failure detection permits a smaller view after a partition; a singleton can
vote for itself. Reconnected groups converge to the same membership view and
candidate. During view transitions requests may briefly receive a retryable
unavailable response. Incomplete or asymmetric connectivity may delay election.

This is availability-first leadership, not Raft consensus. Raft and Ceph require
a majority of the configured cluster and deliberately stop minority partitions.
Here multiple partitions may have leaders simultaneously, as required. Election
terms do not establish a globally serializable history across partitions.

Any node's Wingman chat endpoint forwards requests to the elected leader. An
optional configured Master takes election priority and exclusively runs Wingman
and task scheduling. Lead and its Workers remain local on every enabled node.
Conversation records have stable IDs and are exchanged after rejoin. Responses
and request IDs are durable so retries do not silently create another turn.
The leader dispatches tasks over HTTP; each receiving node executes locally.

## Task boundary

wingman-tasks owns projects, SQLite records and managed file storage, dependencies, assignment,
claims, status, progress, acceptance criteria, test cases and attributed history.
Wingman contains an HTTP client and agent tools, not a second task database.
All agent identities are `agent-name@host-name`, derived from local settings.
Every task mutation records its actor. ProductManager and TechnicalManager can create
and break down tasks; workers claim, report progress and submit evidence.

The central task service serializes claims with expiring leases and fencing
tokens. A partition disconnected from that service can continue chat but cannot
create or claim canonical tasks. Existing workers must stop when their lease
cannot be renewed. No node silently relocates active work or assumes a finished
agent turn proves acceptance. Recovered leases permit explicit safe retry;
uncertain external effects still require inspection.

## References

- IANA port ranges: https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.xhtml
- Raft election and majority requirements: https://raft.github.io/raft.pdf
- Ceph monitor quorum: https://docs.ceph.com/en/latest/rados/operations/add-or-rm-mons/
- Codex app-server protocol: https://learn.chatgpt.com/docs/app-server

## Verification required before completion

For staged rollout, declare remote nodes disabled and validate locally first.
After regression checks, documentation, commit and push, deploy and enable peers. Verify Python-only startup, required configuration, shared
network configuration, local agent execution and actor attribution. Partition and
rejoin semantics are exercised by the simulated-network tests.
Validate direct Lead/Worker creation and continuation through actual CLI runtimes,
and retain task-workflow regression coverage.
Keep measured live evidence outside tracked files; do not substitute this plan
or unit tests for the deployment acceptance checks.
