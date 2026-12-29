# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues of this repository. Use the `gh` CLI for all operations, from a
checkout, where it reads the repository from the git remote.

## The rules

- **One issue is one register row.** The title starts with its row id (`LH-243: …`); ids keep their
  prefixes (`LH` lakehouse, `XC` cross-cutting, `CP` controlplane, `CTL` control lane, `FE` frontend,
  `LOW`, `LIN` lineage), are never renumbered and never reused. Code, commits and docs cite the row id;
  `#n` is the GitHub handle for the same row.
- **No new issue without the owner.** A skill that finds a problem proposes it; it does not open a
  counted issue on its own. Unadmitted findings get the `parked` label and stay out of every count.
- **Labels carry the register's markers:** `blocks-prod`, `criterion-1` … `criterion-5`,
  `phase-1`, `phase-1-after-launch`, `phase-2`, `frontend`, `low`, `parked`, the row's severity tag as
  `severity:high` / `severity:medium` / `severity:low` (an OBSERVATION or an untagged item carries
  none), and the triage labels in `triage-labels.md`.
- **The order lives in the pinned map issue** (label `map`, title `Phase 1 map`): § The map.
- **An issue closes when its fix is deployed and read back live, not when it merges.** Close it with a
  comment that names the helm revision.

## Working a row alongside other people (owner, 2026-10-13)

The assignee field is the only record of who is working on what, so these hold for every row:

- **Claim before code.** The first write on a row is `gh issue edit <n> --add-assignee @me`, before a
  branch, a commit or a test. An assigned row belongs to its assignee; nobody else starts it, and a
  question about it goes on the issue. Unassign (`--remove-assignee @me`) when you stop, so it is free again.
- **Pick from the map.** The next row is the first one in the map's order that is open, unassigned and has no
  open blocker (§ The map); a row whose blocker is open waits.
- **Coherent rows ship together, straight to `main`** (owner, 2026-10-14 and 2026-11-07). One person works the repo,
  so open rows that touch the same seam or the same deploy are one change: one review round, one commit on `main`
  naming each row with `Refs`, proven by the local gates once, pushed, then built, deployed and read back once, each
  row closed by hand on its own closes-when. No branch and no PR: a CI round costs 30-40 minutes and catches nothing
  the local gates miss. A real defect found while working is fixed in that change when it is in or next to the work,
  case by case, instead of being written down for later.
- **One open row per defect.** A row found to describe the same defect as another is closed with the
  `duplicate` label and a comment naming the survivor, and its evidence is copied onto the survivor. A
  row that a spec's row fixes stays its own row, gets a `blocked_by` edge on that one, and the other
  gets a comment naming it, so it closes together and is not built twice.
- **Triage the rows you did not write.** A row opened by someone else, an audit or a finding enters the
  map only through § Triage, with the owner's decisions.

## A spec and its rows

A spec (`spec-driven-development`) is one issue, its title marked `(spec)`. The rows it is split into
(`planning-and-task-breakdown`) are issues of their own, each naming the spec, with its closes-when clauses and a native
`blocked_by` edge to every row it waits for. The owner approves the list before an issue is created. No `SPEC.md`,
`tasks/plan.md` or `tasks/todo.md` is written.

A skill that asks for the spec or the task reads the issue with its comments: `gh issue view <n> --comments`.

## The map

One pinned issue holds the order in which rows are worked. Its body says where things stand, which rows are closed, which
are open and in what order, and what waits for the owner. A row is on the map when its number stands there.

- **What a row waits for** is a native issue dependency, never a line of prose alone. To add one:
  `gh api --method POST repos/<owner>/<repo>/issues/<n>/dependencies/blocked_by -F issue_id=<id>`, where `<id>` is the
  blocker's database id (`gh api repos/<owner>/<repo>/issues/<blocker> --jq .id`), not its number. A row's
  `issue_dependencies_summary.blocked_by` counts its open blockers.
- **When a row closes**, its line moves to the closed rows of the map in the same sitting.

## Triage

Started by the owner only. Asked what needs attention, list the unlabelled issues, those in `needs-triage`, and those in
`needs-info` whose reporter has answered, oldest first. For one issue:

1. Read it whole, with its comments and labels, and search the code by the glossary's terms: what it asks for may
   already be there.
2. Check the claim. Reproduce a bug from the reporter's steps, and say what happened.
3. Recommend a category (`bug` or `enhancement`) and a state (`triage-labels.md`) with the reason, and wait for the
   owner's decision.
4. Apply it, with a comment. `ready-for-agent`: what happens now, what should happen, the closes-when clauses and what
   is out of scope, with no file paths, which go stale. `ready-for-human`: the same, and why no agent can do it.
   `needs-info`: what is established, and the exact questions for the reporter. `wontfix`: the reason; then close it.

Every comment written in triage starts with `> *This was generated by AI during triage.*`

A pull request from outside is no request by itself: what it asks for becomes a row when the owner says so.
