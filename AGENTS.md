# FocusFlow Agent Configuration & Model Routing

This workspace defines five custom agents under `.agents/agents/`:

- `orchestrator` (`.agents/agents/orchestrator/agent.md`) — Main architect and coordinator (`mainAgent: true`, `subagent: false`)
- `coder` (`.agents/agents/coder/agent.md`) — Senior software engineer (`model: pro`)
- `tester` (`.agents/agents/tester/agent.md`) — Independent QA engineer (`model: flash`)
- `supervisor` (`.agents/agents/supervisor/agent.md`) — Technical supervisor (`model: pro`)
- `independent-reviewer` (`.agents/agents/reviewer/agent.md`) — Independent security and code auditor (`model: pro`)

## Recommended Models & Thinking Levels

When running `/swarm` (which supports pinning exact models and thinking levels per worker) or configuring standalone sessions via `/agents`, `/model`, and `/effort`, use these defaults unless the user specifies otherwise:

| Role | Recommended Model | Thinking Level | Subagent Tier (`agent.md`) | Why |
| --- | --- | --- | --- | --- |
| Main Architect / Orchestrator | Orchestrator (Neon planner + Hydrogen executor) | High / Medium | `inherit` | Plans architecture, coordinates implementation, and reviews progress. |
| Coder (`coder`) | Gemini 4 Neon | High | `pro` | Strong reasoning for complex implementation, backend logic, and multi-file changes. |
| Tester (`tester`) | Gemini 4 Hydrogen | High | `flash` | Good for test generation, running tests, debugging, and quick iterations. |
| Supervisor (`supervisor`) | Gemini 4 Carbon | High | `pro` | Inspects architecture, assesses implementation quality, and identifies design problems. |
| Independent Reviewer (`independent-reviewer`) | Gemini 4 Neon | Extra (`xhigh`) | `pro` | Deep review of security, logic, edge cases, and architectural decisions. |

## Usage Notes

- **Swarm (`/swarm`)**: When spawning workers for these roles, check available model names via `swarm` `models` and pin each worker to the recommended model and thinking level above. Give editing workers isolated workspaces (`workspace: "share"`) when multiple workers edit concurrently; keep read-only reviewers/supervisors on `inherit`.
- **Subagents (`invoke_subagent`)**: Custom subagent `.md` frontmatter supports tier values (`inherit`, `flash`, `pro`) rather than exact model IDs or thinking levels, so the `agent.md` files use the closest supported tier (`pro` / `flash`).
- **Main Session**: Select **Orchestrator** in `/model` for the main coordinator conversation.
