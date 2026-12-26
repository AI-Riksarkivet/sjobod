# Durability & deployment tiers

Which parts of the system are **ephemeral compute**, which are the **durable data** that must be backed up, and which
are **external in production**.

## The three tiers

### 1. Ephemeral compute — stateless, roll freely
`catalog`, `maintenance`, the console's static-file server and Dex hold no durable state. They read their config from
env and the secret store and their data from the durable tier below, so they can be killed, scaled or re-imaged at any
time with no data loss.

### 2. Durable data — must persist + be backed up
| Store | Holds | Persistence | Lifecycle |
|-------|-------|-------------|-----------|
| **Object store (S3)** | the **lakehouse**: every Lance table's files, a trashed table's until its purge | the RustFS fixture's PVC in development; the platform's S3 in production | the permanent data asset — lives for months/years |
| **Postgres** | OpenFGA's authz store, and the catalog's database: its governance records (the registries and the trash's records among them) and the provenance of every announced commit (ADR 0230, ADR 0231) | the platform's Postgres; in development the `postgres` fixture's PVC, with no backup | grows with history; permanent |
| **NATS JetStream** | the commit topic's stream (the commit feed a follower reads at the catalog) and the control and maintenance streams | PVC (`fileStore`) | transient (replay window); survives restart so no event is lost across a roll |
| **Secret store** | secrets | none in the chart: the platform's Vault or OpenBao in production (tier 3); the dev OpenBao fixture is in memory and its seed writes it again | permanent, the platform's |

#### Object-store commit safety (conditional writes / CAS) — VALIDATED ✅

Lance's correctness under concurrent writers rests entirely on the object store honoring **put-if-not-exists**
(`If-None-Match: *`): every commit publishes `_versions/N.manifest` conditionally, and the format requires the
store to guarantee **exactly one writer wins** that race (`lance_docs/lance/format/table/transaction.md:15-22` § Storage Primitives). A
store that silently *ignores* the header accepts both PUTs and silently loses a commit — a real failure mode
(GCS S3-interop) that a single-writer smoke test never catches, so a store has to be proven, not assumed.

**RustFS enforces it** ([ADR 0168](adr/0168-the-development-object-store-is-rustfs.md)). Before you trust another store
with the lakehouse, run `make e2e-cas` against it (`LANCE_E2E_S3_ENDPOINT`, and `LANCE_E2E_CREDENTIALS`, a directory
that holds the store-token file). It asserts data invariants, not S3 error names:

1. a second `If-None-Match: *` PUT of a live key is rejected **412** and does not overwrite;
2. 8 threads racing the same key yield **exactly one winner per round**;
3. 8 processes each appending 100 rows to one Lance dataset **all land**, 800 of 800 rows with the full id set intact.

A store that fails cannot hold the lakehouse. The catalog's `managed_versioning` (ADR 0157) is no remedy: it finalizes
each version through a put-if-not-exists on the same store.

### 3. External / managed in production
Development runs every store in-cluster; production names the platform's. What each must provide:
[Deployment](architecture/deployment.md).

| Service | Why external in production | How |
|---------|----------------------|-----|
| **S3 lakehouse** | the permanent system of record: a managed, replicated, lifecycle-policied object store | `objectStore.enabled=false` + `objectStore.externalEndpoint=…` |
| **Postgres** | backups, HA, PITR | `postgres.enabled=false` + `postgres.externalHost=…`, which the render refuses empty |
| **Secret store** | a hardened Vault or OpenBao | `openbao.enabled=false` + `openbao.externalAddr=…`. Each service reads its secrets there under its own login, and there is **no** plaintext-env fallback |
| **OpenFGA** | the authorization every door asks | `openfga.enabled=false` + `auth.fgaApiUrl=…` |
| **Observability** | it should not die with the cluster it observes | `observability.export.endpoint`, the platform's OTLP gateway. In transit a record is durable only to the SDK's in-memory batch per pod, then to the gateway |

`make prod-render-check` renders the production overlay and fails one that dials the development object store, generates
a credential, or renders no SecretStore.

## Data lifecycle — what's permanent vs transient
- **Every governed table** is a Lance table with immutable versions. Old versions age out under the table's maintenance
  policy, in each table's pass: a short delay after a commit and at least once every `maintenance.queue.recheckHours`
  (ADR 0198). The trash purge, the orphan scan and the drift report run in the hourly audit and the daily scan and
  honour protection. Maintenance rewrites no data: compaction and index builds are a bring-your-own job's (ADR 0162).
- **The commit feed** is the commit topic's stream, kept `nats.streamMaxAgeSeconds` (default seven days).
- **Provenance** is kept for good as rows of the catalog's database: a declared input is never deleted (ADR 0231).

## Backup strategy
- **Lakehouse (S3)**: the highest-value asset. The platform's object store, with versioning, cross-region replication
  and lifecycle rules, backs it up; the chart renders no backup of it.
- **The Postgres** (the catalog's database and OpenFGA's): the platform's dumps, WAL archiving and PITR. Sjöbod ships no
  database backup, and the development `postgres` fixture has none.
- **The databases and the object store are restored together**, to one point inside the read-only window. The restore
  point, the procedure and what is proved of it: [RUNBOOK-restore.md](runbooks/RUNBOOK-restore.md).
- **The secret store**: the platform's own backup. The dev OpenBao fixture holds nothing its seed cannot write again.
- **NATS**: transient; no backup needed (a follower identifies an event by its id, so a replayed event is read once).

**RPO and RTO are not stated.** The in-cluster development stores accept the loss of what they hold
([ADR 0033](adr/0033-p4-p7-backups-structural-spofs-the-prod-answer-is.md)).

## Prod profile
`deploy/values-prod.yaml` is the production overlay: auth on, NetworkPolicy on, and the development OpenFGA, Postgres,
object store and secret store off. The environment's own values are layered over it, in the order
[RUNBOOK-prod-install.md](runbooks/RUNBOOK-prod-install.md) gives.
