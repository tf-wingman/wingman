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
- CorporateFixer may read project tasks and communication channels and use the
  authorized live intervention tool. It reports only to Butler and never posts to
  project rooms, publishes code, or sends Telegram directly.
- Seeker and Hunter use isolated maintenance source copies and their separate
  board and room with Butler. Only the coordinator can publish a reviewed revision.
