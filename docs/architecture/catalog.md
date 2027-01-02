# Catalog architecture

How the catalog is built: what it decides and what it leaves to the engines, how it hands out keys to a table's files,
what happens on every request, and how permissions are modelled. What each part of Sjöbod does and which programs run
is on the [architecture overview](index.md). What happens to one write, in order, is in
[`FLOW.md`](../FLOW.md). The HTTP surface is in [`API.md`](../API.md), and where it departs from the Lance Namespace spec is in
[ADR 0020](../adr/0020-feature-gap-minor-deviations-1-7-the-spec-deviation-register.md).

## What this is

A **REST catalog for Lance datasets**: an HTTP service (FastAPI) in which clients create, list and describe namespaces
and tables and read and write table data (Arrow IPC), with **authentication** (OIDC) and **fine-grained authorization**
(OpenFGA). The tables' files lie in object storage as Lance datasets. Think of an Iceberg REST catalog, but for Lance.

## The two planes

```
        CONTROL PLANE                                DATA PLANE
        (the catalog: decides, locates)              (engines: move the bytes)
   ┌──────────────────────────────────────┐      ┌──────────────────────────────┐
   │  - namespaces and tables             │      │  pylance / lancedb / a job   │
   │  - describe -> location + creds      │ ───▶ │  - read and write files      │
   │  - OIDC authn + OpenFGA authz        │      │  - transforms, vector search │
   │  - seeds ownership tuples on create  │      │  - commit new Lance versions │
   └──────────────────────────────────────┘      └──────────────────────────────┘
                    │                                        │
                    ▼                                        ▼
        OpenFGA (tuples)  +  OIDC issuer             Object store (S3)
                                                     (<warehouse root>/<table uuid>)
```

The catalog moves no data between tables. Compute is a **client** of it, so moving data is the user's job, while the rules
a write must satisfy are applied in the catalog's own write path.

### Credential vending & STS — how, and why it matters for the lakehouse

A client asks for a **credential** to reach object storage directly through the spec's own parameter,
`DescribeTable` / `DeclareTable` with `vend_credentials` (`lance_docs/ns_catalog/spec.yaml`), or through Sjöbod's
extension `POST /management/v1/table/{id}/credentials?tier=read|write|maintain`, which names a tier. The spec doors
vend the tier the caller's grants allow, and a write credential reaches neither `_refs/` nor a final manifest. There are
two modes (`vending.mode` in the chart; `services/catalog/src/catalog/core/vending.py`):

1. **`web_identity`, the default.** The catalog exchanges its own projected ServiceAccount token through the store's STS
   `AssumeRoleWithWebIdentity`, with an **inline session policy** for this one table and tier, and gets a short-lived
   `{access_key, secret_key, session_token}` named for the verified caller. The client reads and writes the files
   directly with it. The catalog holds no store key: its own IO signs with a session the same token is exchanged for
   (ADR 0170). RustFS, Ceph RGW and AWS STS serve this call; an AWS deployment needs its regional STS endpoint, for which
   the chart has no value.
2. **`mode_b`.** No credential is vended, and the client uses the catalog's Arrow IPC endpoints.

In either mode the catalog vends no client a credential for a table with a classified column, its owner included: no store
policy can leave a column out of a file (ADR 0148). Its rows are read and written through the catalog's endpoints.

Under web identity `DescribeTable` and `DeclareTable` still name the store (its address and region) in every answer that
holds no key. A Lance client that is not told the store asks AWS for the bucket and reports it missing.

What this gives:

- **Least privilege, per table.** A credential for `acme$silver$features` cannot touch `acme$gold$revenue`, so the
  OpenFGA decision (`can_read_data` / `can_write_data`) also holds where a client reads the store directly.
- **A bounded leak.** A credential ends by itself (`expires_at_millis`). The store does not ask the catalog, so one
  handed out before a grant was taken back works until it expires, at most `vending.ttlSeconds` (900 s, the shortest STS
  allows); the catalog refuses the next one at once.
- **No lasting secret on compute.** A job signs in to the catalog as its own workload identity and gets a fresh credential
  per table.
- **No proxy in the way.** The bytes flow between client and store, so large reads and writes do not pass the catalog.

One key ties this together. A table's uuid, minted by the catalog and kept across a rename (ADR 0173), is what its grants
name (`table:<uuid>`), what its credential is scoped to (`<root>/<uuid>`) and what its provenance is recorded under. Its
name is how every door is addressed.

## Component map

The parts and how they reach each other are drawn on the [architecture overview](index.md#component-map).
In the code, the catalog's package is `services/catalog/src/catalog/`: `api/` (routes, dependencies, security), `core/`
(config and infrastructure) and `services/` (business logic). What the catalog and maintenance share is the
`lakehouse` library, which no client imports.

| Path | Responsibility |
|---|---|
| `services/catalog/src/catalog/main.py` (entrypoint `catalog.main:app`) | App lifespan: build OIDC verifier + OpenFGA client into `app.state`, graceful shutdown |
| `services/catalog/src/catalog/api/security.py` | **Authn** — verify the OIDC token → `CurrentToken` (or fail closed) |
| `services/catalog/src/catalog/api/authz/` | **Authz**, one module per job — `route_guard.authorize` (router-level pre-op `can_*` check) **and** `object_grants.seed_ownership` (post-create grant). The op→`can_*` map (`rungs`) is the only policy logic in the app. |
| `packages/lakehouse/src/lakehouse/governed/fga_*.py` | The shared OpenFGA seam, one module per job: `fga_reads` (`check`/`batch_check`/`list_objects`/`list_users`/`expand_tree`/tuple reads), `fga_writes` (`write_tuples`/`grant_on_create`/revokes/edge moves, audited per tuple), `fga_ids` (user and object ids), `fga_model` (the model as data, `hierarchy_edge_tuples`), `fga_resilience` (retry, circuit, fail-closed), `fga_provision` (store, model, client) |
| `packages/lakehouse/src/lakehouse/governed/auth/model.fga` / `model.json` / `model.fga.yaml` | The authorization **model**: the DSL (the source of truth), the JSON the app loads, and the model's tests |
| `services/catalog/src/catalog/api/v1/endpoints/*` | Thin HTTP handlers → `core.native`/`services.tables` for the backend, `object_grants.seed_ownership` for grants |
| `services/catalog/src/catalog/core/native.py`, `services/tables/` | Call pylance (run in a threadpool — it's blocking) |
| `services/catalog/src/catalog/core/config.py` | `pydantic-settings` (env-driven config, see [Configuration](../getting-started/configuration.md)) |

## Request lifecycle (what happens on every call)

```
HTTP request
  │
  ├─ A row door's request is passed on whole to the rows pods, which do everything below  (catalog/api/row_doors.py, ADR 0239)
  │
  ├─ 1. Authn  (catalog/api/security.py)
  │      verify the OIDC JWT (signature via JWKS, iss/aud/exp, alg allowlist).
  │      → CurrentToken (the caller's sub) or 401. Fail closed if verifier missing → 503.
  │
  ├─ 2. Authz  (catalog/api/authz/route_guard.py, `authorize` — a router-level dependency)
  │      derive (object, can_* relation) from the route, e.g.
  │        describe table  -> check can_get_metadata on table:<uuid>
  │        insert  table   -> check can_write_data   on table:<uuid>
  │        drop    table   -> check can_drop         on table:<uuid>   (modifier tier)
  │        create  table   -> check can_create_table on the PARENT    (create-on-parent)
  │      OpenFGA says yes/no. No → 403. OpenFGA down → 503 (never silent allow).
  │
  ├─ 2b. Overwrite gate  (create mode=Overwrite of an EXISTING table, in the create handler)
  │      Overwrite is spec-defined as drop+recreate, so it ADDITIONALLY requires modifier-tier
  │      can_overwrite on the existing table — BEFORE the destructive write. Without it a mere
  │      namespace writer could overwrite (destroy) another user's table's rows.
  │
  ├─ 3. Handler  (catalog/api/v1/endpoints/*)
  │      run the pylance backend op in a threadpool (it's blocking I/O).
  │
  ├─ 4. Seed  (only on create — object_grants.seed_ownership)
  │      write owner + parent tuples for the new object so the creator keeps access
  │      and the new object inherits the cascade. No-op when FGA is off/unauthenticated.
  │
  └─ 4b. Revoke  (a destructive table drop or a deregister — object_grants.revoke_ownership; a dropped
         namespace and its subtree — object_grants.end_removed_subtree)
         delete EVERY tuple on the removed object's uuid. No later object holds that uuid
         (ADR 0173 §8), so a re-created name inherits nothing either way: the revoke keeps the
         store from holding grants on nothing. A recoverable drop revokes nothing (its owner must
         be able to undrop it); once maintenance's purge has deleted the bytes, it asks the
         catalog to end the trash record (DELETE /management/v1/trash/{kind}/{uuid}) and the
         catalog revokes then. A rename writes no tuple but a moved parent edge, and an
         Overwrite keeps every grant.
```

## The authorization model (OpenFGA)

### Types, rungs and actions

```
estate                       (the root the estate admin's rungs are held on)
project                      (the tenant: admins, members, roles, label definitions)
  └── warehouse              (one bucket; its id is the first segment of every name in it: acme)
        └── namespace        (self-nesting: acme$bronze, acme$bronze$domain1, …)
              └── table      (acme$bronze$images; held by its uuid, `table:<uuid>`)

types:   user, role, revision, tuple_migration, estate, project, warehouse, namespace, table, lock, classification, materialized_view
subjects: user:<sub>  AND  role:<name>#assignee   (grant a team/role, not just a person)
rungs:   owner ⊇ modifier ⊇ writer ⊇ reader ⊇ describer   (concentric; cascade DOWN via `parent`)
actions: can_get_metadata, can_read_data, can_write_data, can_drop, can_deregister,
         can_delete, can_create_table, can_create_namespace, …   (the app checks THESE)
```

- **Concentric**: each rung holds the ones after it. `describer` sees an object and reads no row; `modifier` runs its
  lifecycle and hands out no access (ADR 0227).
- **Cascade**: a grant on a namespace flows to its nested namespaces and tables via the
  `parent` edge (which `seed_ownership` writes on create).
- **Roles as subjects**: `role:data_eng#assignee` can be granted a rung on any object;
  add people to the role and they all inherit it. A team is a role: the model has no `team` type.
- **`can_*` actions**: the app never checks a raw rung; it checks an action like `can_write_data`, and the *model*
  decides which rung that takes. Move the policy in the model, not the code.

### Rungs beside the ladder

`creator`, on a warehouse or a namespace, creates tables and namespaces there and reads no table it did not make.
`registrar`, on a warehouse, registers files that already lie in its bucket as tables, in a namespace its holder may
modify; alone it shows and does nothing.
`tagger` creates and moves a table's tags (`can_create_tag`, `can_update_tag`), which a modifier may also do. What the
console shows each caller is in [`AUTHZ.md`](../AUTHZ.md).

## Write governance: the run rule and labels

What a write must fulfil (the run rule, a table's data contract, the reserved keys) is in
[`WRITE-GOVERNANCE.md`](../WRITE-GOVERNANCE.md). Two facts of it shape the catalog:

- The run rule and the labels are records in the catalog, never read from a name or a path. A table the catalog makes
  lies at `<warehouse root>/<table uuid>` whatever its namespace declares (ADR 0173 §5).
- The platform has no layering vocabulary. A project that layers its data bronze → silver → gold defines that as a label,
  and an ordinary label authorizes nothing
  ([ADR 0211](../adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md)). One defined as a lock
  refuses whoever it does not let in
  ([ADR 0245](../adr/0245-a-lock-takes-rows-away-in-the-authorization-model.md)).

## "Commit auth" — what it is and how it's already handled

A **commit** is a new Lance version, written through a catalog door or by a stock client's `CreateTableVersion`. Both go
through `authorize`: the check is `can_write_data` for a write door and `can_create_version` for a stock client's commit.

A stock client learns that it must commit here because the catalog answers `managed_versioning=true`. The catalog judges
the version the client staged (the operation's rung, file versions, bases, footers, the primary key, the reserved keys, the
data contract) and only then finalizes it (ADR 0157; `catalog/services/managed_versions.py`).

## Lineage (OpenLineage) — a *separate* axis

Permission says who may commit, Lance's versions say what changed, and provenance says what it was made from. The catalog
keeps provenance as rows of its own database and announces each commit; the lineage graph is a client's tool.
[`LINEAGE.md`](../LINEAGE.md) has all of it.

## How to run / verify (dev)

```bash
make governance-chain   # Dagger services: catalog + Dex + OpenFGA + Postgres + RustFS
```

It shows an anonymous call answered 401, a create that seeds its creator's tuples, and an outsider refused. The offline
tests and the other gates are in the [quick start](../getting-started/index.md).
