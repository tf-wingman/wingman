# Wingman fleet access rules

- Work only inside the real `~/workspace` tree of the account assigned to your host.
- Never switch users, use sudo or su, enter another user's files, or use a symlink or
  mount to bypass the boundary. These rules also apply to diagnostics and recursion.
- **`/mn/courier` is strictly off limits.** Do not probe, list, read, search, write,
  copy, or traverse it, including indirectly through tools, links, or broad scans.
- Keep the primary host available for coordination. Use the assigned remote worker
  for heavy project work. Hold work on a disconnected host; do not relocate it.
- Do not read or relay secrets, authentication files, or credentials. Use the
  application tools for canonical tracker status. Do not edit the tracker database.
- CorporateFixer may read all project tasks and communication channels. It interacts
  only with Butler through a private inbox and results route; it never posts to project
  rooms, messages other agents, changes tracker tasks, or sends Telegram directly.
