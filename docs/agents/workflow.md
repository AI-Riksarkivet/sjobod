# The skills, and where Sjöbod's own rules hold

The steps from idea to release are the skills of the `agent-skills` plugin (`addyosmani/agent-skills`, MIT), in the order
`CLAUDE.md` § Workflow gives; `.claude/settings.json` turns the plugin on for this repository. They are written for any
project. Where one says otherwise than this repository does, this repository's rule holds.

## Which skill goes with which work

The skill in the middle says how such work is done, the one on the right how it is done here. On its own ground the one on
the right comes first. A skill of the plugin is loaded as `agent-skills:<name>`.

| The work | `agent-skills` | With it |
| --- | --- | --- |
| A wish that is not clear yet | `interview-me`; `idea-refine` where there is only a rough idea | the owner starts it, as they start a spec, a plan and a build |
| Any change to code | `incremental-implementation` and `test-driven-development`, then `code-simplification` on what was written | the language's skill (`writing-python`, `writing-typescript`, `cc-skills-golang`); for a test `testing-python` and `sjobod-testing` |
| A door of the catalog | `api-and-interface-design` | `sjobod-lance-catalog`, `fastapi` |
| Sign-in, authorization, a credential, anything a caller sends | `security-and-hardening` | `openfga` for the model |
| A page of the console | `frontend-ui-engineering`; `accessibility-engineering` where a control is new | `sjobod-frontend`, `sjobod-styling`, the Svelte skills |
| Something slow, or large in memory | `performance-optimization`: measured first | |
| What Lance, Postgres, OpenFGA, Kubernetes or a library does | `source-driven-development` | `lance_docs/` for Lance; else the source at the pinned version, or a measurement |
| A choice that is hard to go back on, or a claim a test can hardly settle (a race, an order of events) | `doubt-driven-development`, then `documentation-and-adrs` | `docs/adr/README.md` for the format |
| Logs, metrics, traces, an alert | `observability-and-instrumentation` | `otel` |
| CI, an image, the chart | `ci-cd-and-automation` | `dagger`, `dockerfile`, `sjobod-helm` |
| Something is broken | `debugging-and-error-recovery` | `lessons.md`, the traps this estate has taught |
| Something is taken out | `deprecation-and-migration` | |
| A page of the documentation | `documentation-and-adrs` | `zensical-authoring`; `docs/contributions/CONTRIBUTING.md` § Documentation |
| A rules file, a skill, the brief of an agent | `context-engineering` | |
| A deploy, a release | `shipping-and-launch` | `sjobod-helm`; `docs/architecture/deployment.md` |
| A commit | `git-workflow-and-versioning` | `issue-tracker.md`, and the commit hooks in `prek.toml` |

## Where Sjöbod's rule holds

| A skill says | Here |
| --- | --- |
| The spec is `SPEC.md`, the plan `tasks/plan.md`, its tasks `tasks/todo.md` | The spec and its rows are issues, in the map's order (`issue-tracker.md`). `/agent-skills:build auto`, which reads those files, is not used |
| An intent goes into `docs/intent/`, an idea into `docs/ideas/` | A comment on the spec's issue, or nowhere |
| Ask one question at a time | Several at once through the multi-question tool, each option with its what, how and why |
| Offer a second opinion from another vendor's model in every round of doubt | A fresh reviewer is the second opinion; the owner is asked only what cannot be settled without them |
| Stop after each task, or commit each one | A started row is worked to its closes-when, and coherent rows land as one reviewed commit |
| Short-lived branches, pull requests, a changelog | Straight to `main` after the review and the gates, under Conventional Commits; the row's closing comment names the helm revision |
| About 80 % unit tests, and a test for every new behaviour | Integration tests are the keepers, and a change adds at most one test per closes-when clause, in place of the one at the same seam |
| One reviewer on five axes, with findings from `Critical` to `FYI` | Two reviewers (below), who list only what they would block the merge for |
| Note a defect beside the work, and leave it | It is fixed in the same change when it is in or next to the work |
| Feature flags, staged rollouts, a time in which old and new both work | None before production: the thing is changed and every consumer moves in the same commit |
| An old decision record is never deleted | A record a later one replaces whole is deleted; its row in `docs/adr/README.md` keeps the reason and the last commit that holds it |
| Three personas give a go or a no-go | The review, the gates and the live read-back are that decision; `make helm-rollback REV=<revision>` is the way back |
| Chrome DevTools MCP | `playwright-cli` for a walk, Playwright for what stays as a test |
| Mobile first, tried from 320 px | Desktop only, 1280 px and up |
| `npm`, `npx` and `docker` in the examples | `bun`, `bunx`, `uv run` and `scripts/dagger.sh`, or the `make` target that does it |
| Settings and secrets in `.env` or the environment | Settings come from the chart, and no secret passes through the environment |
| `CONSTRAINTS.md` holds the bar for quality | `CLAUDE.md`, the lint rules, the import contracts and the gates hold it |

## The review

Two reviewers read a change side by side, each an agent with a context of its own (`CLAUDE.md` § Engineering principles,
Delegation), on a clean checkout of the commit under review. Both read `code-review-and-quality`, trace or run what shows
a finding, and report by `CLAUDE.md` § Engineering principles, Stopping rules.

- **Standards and security** reads `security-and-hardening`, and in full the references of the language and plane skills
  the change falls under.
- **Spec and use** reads the row with its comments, judges each closes-when clause, and runs the red check of each new
  test. Where a person sees the change it also reads `frontend-ui-engineering` and `accessibility-engineering`, and walks
  the page with `playwright-cli`.
