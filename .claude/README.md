# Claude Code Setup

**Shared** language/toolchain skills come from the **`ra-skills`** marketplace — not vendored here, so there's one canonical copy and no cross-repo drift.

Sjöbod's **own project skills** live in `.claude/skills/` — they describe Sjöbod's internals and evolve with the code,
so they stay in this repo. Each `SKILL.md` holds what every reader needs and a table that names the file under
`references/` for each kind of work:

| Skill | Covers |
| --- | --- |
| `sjobod-architecture` | Workspace planes, globbed membership, the `service_app` factory, deployables, and which seam meets a need for a queue, a schedule, a secret or a setting |
| `sjobod-services-fleet` | The services, their ports and database roles, the Gateway routes to them, what a 404, 401, 403 or 5xx through the edge means |
| `sjobod-frontend` | The console SPA: route tree, browser PKCE sign-in, data layer, gates |
| `sjobod-styling` | How the console uses `@ui-kit/core`: its stylesheet, tokens, the appearance, vendor sheets |
| `sjobod-lance-catalog` | The Lance Namespace spec, the catalog's hierarchy, guards, registries, protection/trash, maintenance |
| `sjobod-notifications` | The producer's side of the targeting contract the lakehouse's events publish for any notifier |
| `sjobod-rustfs` | RustFS as the dev/CI object store: its zero-trust model, S3 behaviour, provisioning, traps |
| `sjobod-testing` | Sjöbod's pytest wiring, its real-collaborator fixtures, the row rule for adding tests |
| `sjobod-helm` | The product chart, its release and the development fixtures: upgrade flags, identities and secrets, subcharts, the 1 MiB ceiling |
| `sjobod-presentations` | Decks and explanatory drawings: one claim and one picture per slide, which form shows which mechanism, the drawing kit, the research behind it |
| `openfga` | Authorization modelling (forked from OpenFGA's upstream skill v1.2.1: Python SDK only, with Sjöbod's model paths) |
| `mise` | The tools of `mise.toml`: mise's own skill with its documentation. No file of this repository: `make claude-bootstrap` links the one of the version `bin/mise` runs |

**Keeping them true:** every claim in these skills is meant to be traceable to a file. When code moves and a skill contradicts it, fix the skill in the same commit. A claim that is checkable should become a gate (an import-linter contract, a ruff or oxlint rule, a lint script such as `scripts/lakehouse_names_no_client.py`, a behaviour test) rather than prose.

**How work moves** from an idea to a release is the `agent-skills` plugin (`addyosmani/agent-skills`):
`docs/agents/workflow.md` says which of its skills goes with which work, and where this repository's own rules hold.

The full list of shared skills, plugins and servers is in ra-skills' README (§ What we use).

## Setup

```bash
make claude-bootstrap   # idempotent — re-run anytime
```

Driven entirely from `.claude/settings.json` (the single source of truth): it registers the svelte MCP, adds the declared marketplaces, and installs the enabled plugins at project scope. To change a skill, edit it in **ra-skills**, then re-run this (or `claude plugin update <name>@ra-skills`).

> **No root `.mcp.json` by design** — the svelte MCP is registered at `local` scope by the `claude mcp add` line in the `Makefile`.
> **Toolchain:** Bun only (`bun` / `bunx`), never `npm` / `pnpm`.

## Troubleshooting

- **Skill missing?** Run `make claude-bootstrap`, then check `claude plugin list`.
- **Drift?** `.claude/settings.json` is authoritative; `.claude/settings.local.json` is personal-only.
