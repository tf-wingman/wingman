# Wingman

Wingman runs a collection of named agents for work such as software
development, contract review, and financial review. The first monorepo
component is the Python backend. FastAPI serves the local service. SQLite
stores Wingman-owned state. Add Redis only for a demonstrated cross-process
use case.

## Agent invocation

A Wingman agent has a stable ID, a display name, a coding-agent connector,
instructions, a memory policy, and references to its tool and MCP choices. A
work request provides a prompt, context, attachment references, and tool-use
instructions. The harness resolves the agent's configuration and invokes a
coding CLI through its connector.

Wingman owns conversation routing and CLI turn execution. A separate task
product owns task intake, assignment, scheduling, status, completion reporting,
and acceptance. Wingman turn outcomes describe the CLI execution only.

## Module boundaries

| Module | Owns |
| --- | --- |
| `communication/` | Platform connections, inbound and outbound messages and files, agent routing, and Discord voice transport. Telegram and Discord live in separate subpackages. |
| `coding_agents/` | CLI sessions and turns, provider event translation, and process lifecycle. Codex, OpenCode, and Claude Code live in separate subpackages. |
| `tools/` | Reserved for the tool and MCP registry and its policies. |
| `harness/` | Agent identity and instructions, conversation ownership, and memory storage, retrieval, and extraction. |

The application composes the modules. Communication adapters resolve a route
and hand the message to the harness. The harness calls a connector using
provider-neutral input. The connector returns typed turn events. Platform API
objects and CLI protocol messages stay in their respective adapters.

## Communication

Configuration binds a Telegram bot or a Discord bot and guild to a named
Wingman agent. Stable platform IDs identify bots and routes. Display names
make the config readable. Bot credentials are referenced by name and supplied
from the execution environment. A reply uses the route that received the
message, including its topic or thread when present.

Both adapters handle text and attachments. The common message contract carries
the sender, conversation, prompt text, and file references. Each adapter owns
its platform limits and delivery behavior. Discord voice adds a separate
transport for receiving and sending audio in an authorized voice channel.
Discord requires DAVE encryption for voice calls. The implementation must
prove two-way audio and disconnection with the selected library.
https://docs.discord.com/developers/topics/voice-connections

## Coding agent control

The common connector contract covers starting or resuming a session, running
a turn, streaming results, interrupting, and closing. Each connector exposes
its supported capabilities. The harness binds a provider session to a
Wingman conversation and its working directory. Session identity stays intact
when a resume attempt fails.

| Connector | Programmatic interface |
| --- | --- |
| Codex | `codex app-server` using JSON-RPC over stdio. |
| OpenCode | `opencode acp` using the Agent Client Protocol over stdio. |
| Claude Code | Proposed `claude --print` with `stream-json` input and output. Verify resume, interrupt, and permission handling with an installed CLI before claiming support. |

https://learn.chatgpt.com/docs/app-server

https://opencode.ai/docs/cli/acp/

https://code.claude.com/docs/en/cli-reference

## State and configuration

The service takes an explicit TOML file. Deployment configuration and raw
credentials live outside the repository. The first backend verifies its
configured SQLite database at startup and exposes `GET /health`. Add schema
when the harness introduces its first durable record.

Conversation history and learned memories are distinct records. Conversation
history belongs to its authorized route or an explicitly shared conversation.
Learned memory belongs to an agent under its configured policy and carries a
source reference. The plan tracks the initial memory and voice policies.

The first backend foundation provides service configuration and health.
Agent turns, chat adapters, memory extraction, and voice remain planned.
