# Wingman development

Develop Wingman in this checkout. Leave the research and alternative checkouts untouched.
Use the configured remote worker for builds, tests, browsers and heavy project execution.
Keep the coordinator available for Telegram and its native UI. Preserve existing project
placement and prefer the remote worker for new projects.
Lost SSH execution hosts must keep retrying automatically with bounded backoff until available;
preserve queued work and durable thread identities, and never silently relocate work to the Mac.
Read DIRECTIVES/INDEX.md and DIRECTIVES/PLANS/IMPLEMENTATION.md before changes.
Keep credentials in ignored `.secret` and machine details in ignored `hosts.local.json`.
Never copy either into source, prompts, logs, screenshots, or shareable documentation.
Generated products belong in ~/neuralForge/wingman, never this source checkout.
After Wingman is operational, its agents are directed only by the human Telegram channel.
The development agent may observe and repair Wingman infrastructure, but must not send instructions
to Wingman agents, edit their project directives/tickets, or implement the generated products.
