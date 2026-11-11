# Wingman development

Each checkout runs an independent node. Use standard distributed systems terms:
node, cluster, candidate, leader, follower, term, vote, membership, partition.
The human interface is an unauthenticated web chat with Butler.
Project and task state belongs to the separate wingman-tasks service.

Commit focused changes and push directly to main after appropriate checks.
Keep all account names, host addresses, private paths, credentials, deployment
configuration and live test evidence in ignored local files. Public examples use
loopback addresses and generic identifiers. Never commit local task data.

Read DIRECTIVES/SPECS/DISTRIBUTED.md before changing cluster behavior.
Preserve unrelated work and existing product processes during deployment.
Agent products belong in the configured workspace, outside this source checkout.
Honor local excluded-path policy. Never enter another account's files or bypass
the configured workspace boundary through links or mounts.
Use the user's uv, nvm and rustup toolchains for their respective languages.
