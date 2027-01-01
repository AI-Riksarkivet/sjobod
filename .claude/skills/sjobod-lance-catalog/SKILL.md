---
name: sjobod-lance-catalog
description: "The Lance catalog and the governance layer above it — the Lance Namespace spec (54 ops, the 24-code problem+json error model, the `POST /v1/<object>/{id}/<action>` route grammar) and Sjöbod's own `project > warehouse > namespace > table` hierarchy (a name's first segment is its warehouse): the guards, the registries, the declaration git holds, protection/trash, and `services/maintenance`. Use when adding or changing a catalog endpoint; raising an error from the catalog; touching the hierarchy guards, the project/warehouse registries, the declaration (the estate declaration the catalog converges, the tenant resources the operator reconciles, `managed_by: git`) or `seed_ownership`; designing create/drop/undrop/cascade or protection semantics; working on compaction, maintenance's work queue and a table's pass, the hourly audit or the daily scan, a table's orphan check and the residue it deletes, or the reconciler; or answering \"is this spec-conformant\"."
---

# Sjöbod lance catalog: the spec and the estate's layer above it

Two contracts stack here, and confusing them is how bugs happen:

1. The Lance Namespace spec (lance.org/format/namespace/) — operations, error codes, REST grammar. Defines ONLY
   namespaces (recursive) + tables, and explicitly prescribes no hierarchy enforcement and nothing above a namespace.
2. Sjöbod's hierarchy — `project > warehouse > namespace > table`. Everything above a namespace is OURS: our objects,
   our guards, our lifecycle. The spec neither requires nor forbids it.

This page holds what every change needs. The rest is one file per subject under `references/`, each readable on its own:
pick yours in the routing table and leave the others.

## Which file to read

| Working on | Read |
| --- | --- |
| a new or changed route: its name, permission, OpenAPI errors, `Retry-After`, `Idempotency-Key`, the read-only window; a limit on a request's rows or SQL; "is this spec-conformant" | `references/doors-and-errors.md` |
| what a name may be, the path's reading, the warehouse segment, a uuid; a 404 against a 403; a listing or its page token; the decision door; a door that must act on the object it authorized | `references/names-and-resolution.md` |
| create, declare, register, rename, deregister; a location already held; a step left owed and the `catalog-owed-steps` timer; a table's schema metadata or key columns | `references/table-rows.md` |
| a drop, an undrop, a namespace cascade and its fence, the trash and its doors, a grace period, `protected`, `force`, `purge` | `references/drops-and-trash.md` |
| a warehouse's row, create, delete or `purge_bucket`; its bucket, a missing or reserved bucket; a root's `__manifest` and its reclaim | `references/warehouses.md` |
| projects, administrators, roles, offboarding; the order of grant writes; a ghost, the grant census, a link repair; the OpenFGA store, its boot and tuple migrations; seeding | `references/grants-and-projects.md` |
| `managed_by: git`, `adopt`, `release`, the operator's identity, `declared_grants`, the estate's administrators and service roles | `references/declaration.md` |
| `sjobod.requires_run`, `write_judge`, the `x-sjobod-*` headers, the upstream, downstream and provenance doors; labels; a data contract | `references/run-rule-labels-contracts.md` |
| a door that commits to a table (`commit_stamped`), a commit turn, a commit's author, an event or filing (`events_owed`, `Announcer`), the relay, the commit reconcile, the commit feed | `references/commits-and-announcements.md` |
| `POST /v1/table/{id}/version/create`: what a stock client's commit is judged on, a bring-your-own compaction or index commit | `references/version-create.md` |
| a feature flag, a gate on cleanup or compaction, `tree/`, a base path; a branch or a hidden branch, a tag, a registered shallow clone and its ending | `references/flags-branches-tags-clones.md` |
| a vend door, a tier, a session policy, an external blob base, an overwritten file, a classified column | `references/vending.md` |
| an erasure obligation, its verification, derived tables, the release of its pins | `references/erasure.md` |
| a maintenance policy, the task queue, a table's pass, version expiry, the due list, `version/delete`, a history hold | `references/maintenance.md` |
| the hourly audit, the daily scan, the reconciler's categories, the orphan check, a table's data directories, comparing two locations | `references/drift-and-orphans.md` |
| what a table of schema `sjobod` holds and who may write it, a migration, the schema floor, the upgrade lanes, backup and restore | `references/database.md` |

A change that crosses two rows reads both files. A drop that also deletes a warehouse, for one, reads
`drops-and-trash.md` and `warehouses.md`.

## The error contract: never invent a status

The spec defines 24 numeric error codes (0–23) — 22/23 are `TableBranchNotFound` / `TableBranchAlreadyExists`, added
with the branch ops — identical across Python/Java/Rust/REST; clients dispatch on the code, not the HTTP status. On
the wire they are RFC 9457 problem bodies (`application/problem+json`).

The one rule, at every door (the catalog's, maintenance's and the issuer mirror's; ADR 0226): a door raises
`lance_namespace` typed errors (`InvalidInputError`, `NamespaceNotFoundError`, …) and lets
`lakehouse/problems/ns_errors.py::install_problem_handlers` translate — it maps all 24 codes (not-founds → 404,
already-exists/not-empty/concurrent → 409, `InvalidInput` → 400, `PermissionDenied` → 403, `Unauthenticated` → 401,
`Unsupported` → 406 (the spec's own status), `Throttling` → 429).

Never raise `HTTPException` with a hand-picked status for a domain error: a generated client understands only the
spec's statuses. `NamespaceNotEmpty → 409` is the spec's own error for "container refuses while full" — use it, don't
mint one.

## Sjöbod's hierarchy

```text
project (tenant)  >  warehouse (ONE bucket; a project holds MANY)  >  namespace (self-nesting)  >  table
```

Three layers, each owned in ONE place:

| Layer | Owner |
| --- | --- |
| shape (what can exist) | the guards in `catalog/api/authz/` — `hierarchy.require_parent_exists` (a table's namespace must exist; rename destinations too), `request_reads._require_a_name_inside_a_warehouse` (a namespace id names a warehouse first and a table or view id has three segments; a one-segment namespace id reaches only the warehouse's read doors), `request_reads.require_rename_within_its_warehouse`, `hierarchy.require_project_exists` (a warehouse's project must have a row whose delete has not started — 404 naming `POST /management/v1/projects`), `hierarchy.require_not_protected` (deletion protection — the `force` rule is in `references/drops-and-trash.md`) |
| who | the FGA model's `can_*` relations (`lakehouse/governed/auth/model.fga`) — the app never invents policy |
| what is possible NOW | the registries, checked BEFORE the native write: project rows (`sjobod.projects`: `lakehouse.records.project_records`, written by `catalog/services/projects.py`) and warehouse rows (`sjobod.warehouses`: `lakehouse.records.warehouse_records`, written by `catalog/services/warehouses.py`), each warehouse naming its project by a foreign key and its bucket under a unique constraint, its root its bucket's, read by a name's first segment |

A tenant exists when its row does, not when a warehouse implies it and not when OpenFGA holds tuples for it.

Check order at every create door: identity (401) → shape (`InvalidInput` 400, the warehouse rule included) → authz
(403, or 404 for a parent missing or hidden beneath something the caller sees) → parent exists (404, reached with
authorization off) → conflict (409) → tuples → native write → events for a table; a warehouse's create looks for its
project (404) before it asks authz.

Guards run BEFORE `native.call` — rejecting after leaves a real Lance object with no authz parent.

- Creates are top-down: parent must EXIST (registry), gated on the parent's `can_*`.
- Deletes are bottom-up: a container refuses 409, naming its contents, a warehouse's restorable trash
  (`TrashRecord.is_restorable`) among them; `cascade` is explicit; warehouse delete gates on the PROJECT's
  `can_administer`; bucket purge is a separate opt-in; project delete has no cascade at all.

## Where which state lives

The object store holds the tables, each root's `__manifest`, and no record of the catalog's own. That state is rows of
the catalog's Postgres database, schema `sjobod`. What it keeps for a table or a namespace is keyed by the object's uuid,
never by its name; only a base record is keyed by the table's location.

| State | Store | Details |
| --- | --- | --- |
| a table's data and versions; the commit point (the manifest's put-if-absent) | Lance datasets on object storage | `database.md` |
| which names exist: tables and namespaces | each root's `__manifest` | `names-and-resolution.md`, `warehouses.md` |
| projects, warehouses with their bucket | `projects`, `warehouses` | `grants-and-projects.md`, `warehouses.md` |
| a table's location, the step it owes, protection, the trash | `governed_objects`, `data_directories` | `table-rows.md`, `drops-and-trash.md` |
| the bases a table may declare; the end of a clone; hidden branches | `base_records`, `base_entries`, `clone_endings`, `hidden_branches` | `flags-branches-tags-clones.md`, `vending.md` |
| roles, data contracts, labels, maintenance policies | `roles`, `contracts`, `label_definitions`, `labels`, `maintenance_policies` | `database.md`, `run-rule-labels-contracts.md` |
| the grants git declared | `declared_grants` | `declaration.md` |
| events and filings | `events_owed` | `commits-and-announcements.md` |
| provenance | `provenance`, `provenance_links`, `provenance_declared`, `provenance_tables` | `database.md`, `run-rule-labels-contracts.md` |
| the records about a commit | `commit_authors`, `commit_pending`, `commit_marks`, `commit_turns`, `committed_files`, `history_holds` | `commits-and-announcements.md`, `vending.md`, `maintenance.md` |
| erasures | `erasure_obligations`, `erasure_releases` | `erasure.md` |
| maintenance's due list, cadence stamps, last outcomes, drift counts | `maintenance_due`, `cadence_stamps`, `maintenance_outcomes`, `drift_counts` | `maintenance.md`, `drift-and-orphans.md` |
| offboarded principals, their profiles | `principals`, `principal_profiles` | `grants-and-projects.md`, `database.md` |
| the permits people give machine accounts | `permits`, `permit_objects` | `grants-and-projects.md`, `database.md` |
| where a lock lies, whom it lets in, who manages it | `lock_places`, `lock_holders` | `run-rule-labels-contracts.md` |
| timer windows, idempotency keys | `timer_windows`, `idempotency_keys` | `database.md`, `doors-and-errors.md` |
| who may do what | OpenFGA, on the platform's Postgres | `grants-and-projects.md` |
