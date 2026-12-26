# End-to-end flow — what happens to a write, in order

How data enters the lakehouse, moves between tables and is traced. Each step links to the page about its part. The
lakehouse runs no ingest, no stage, no training and no engine
([ADR 0154](adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md),
[ADR 0155](adr/0155-the-medallion-is-tier-governance-in-the-catalog.md)): every write below is a client's, and the
lakehouse governs, records and announces it.

```
 a client (the user's pipeline, on its own compute)
   │  namespace doors: CreateTable / InsertIntoTable / MergeInsertIntoTable / DeclareTable / RegisterTable
   ▼
 catalog ── authorizes (OpenFGA), commits the Lance write, records its run and inputs as provenance rows,
   │        announces it ──pub(lineage.events.v1)──▶ the commit feed (GET /management/v1/commit-events)
   │        and answers a table's upstream, downstream and a version's run
 the user's pipeline (on its own compute) reads one table, writes the next through the catalog naming its run and
   │  inputs; and again for each table it derives
   ▼
 maintenance ── per-table passes on a work queue: expires versions, lists due work; audit, orphan scan, purge ── emits maintenance lineage
```

## 1. A client writes, through the catalog

Data enters only through the catalog's Lance Namespace doors, the five named above (`lance_docs/ns_catalog/spec.yaml`).
No lakehouse service fetches source bytes or lists an external store. The writer is a client on its own compute: a job
that brings data in from outside, or a pipeline that moves data between tables. Each door authorizes the caller on
OpenFGA, and the write judge applies the run rule, before it commits.

→ [`WRITE-GOVERNANCE.md`](WRITE-GOVERNANCE.md) · code: `services/catalog` · a whole pipeline to read or run:
`tests/e2e-py/test_a_bring_your_own_pipeline_runs_end_to_end.py`

## 2. The catalog announces the commit

The catalog announces every committed write as an OpenLineage event on `lineage.events.v1`: a write of rows, and any that
names its inputs, as a `COMPLETE` `RunEvent`, and every other change of a table's definition (a create without rows, a
drop, a change of its columns) as a `DatasetEvent`. The event names the table, the Lance version the write produced, the
branch it landed on, the project and the verified author, and it is signed with the catalog's key.

→ [`COMMIT-EVENTS.md`](COMMIT-EVENTS.md) · code: `services/catalog/src/catalog/core/lineage_emit.py`

## 3. The catalog keeps its provenance

With the event each commit owes, in the same transaction, the catalog writes the commit's run, job, author, table,
ref and version, and each input table at its version, as rows of its own database
([ADR 0231](adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md)). A table's upstream, its
downstream and the run behind one version are answered from those rows. A full lineage graph (run history, column lineage)
is a client's tool, which follows the commit feed.

→ [`LINEAGE.md`](LINEAGE.md) · code: `services/catalog/src/catalog/services/provenance.py`,
`services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`

## 4. The user's pipeline moves the data on

A pipeline learns of a committed write by following the catalog's commit feed (`GET /management/v1/commit-events`)
forward with its own token; the NATS topics are internal. It reads the table, transforms on its own compute and writes the
next table through the catalog's doors (step 1 again), naming its run and inputs so the catalog records what the output
derives from. Under the run rule it must name them. A version it has vetted it marks with a Lance tag of its own; the
catalog knows no such tag
([ADR 0212](adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md)).

→ [`COMMIT-EVENTS.md`](COMMIT-EVENTS.md) · how a write names its run: [Use Sjöbod from Python](getting-started/python.md#name-the-run-and-its-inputs)

## 5. Maintenance — data lifecycle

The maintenance service decides what is due and rewrites no data (ADR 0162). Its replicas share a NATS
JetStream work queue that holds one task per table (ADR 0198): a commit holds its table's pass a short delay out
(`maintenance.queue.commitPassDelaySeconds`), and each pass schedules the table's next, at least once every
`maintenance.queue.recheckHours`. A pass expires the table's old versions once 20 are reclaimable
(`MAINTENANCE_MIN_VERSIONS_TO_EXPIRE`), checks the files its commits recorded, and records whether a compaction or an
index optimize is due (`GET /management/v1/maintenance/due`). The hourly audit runs the cross-store drift report and its
repairs, and the daily scan adds the orphan scan, the listing floors and the trash purge. Each expiry that reclaims
versions gets a versionless `expire_versions` maintenance run report, a signed row the catalog's relay publishes on
the commit topic, so the work shows up in the feed; a report no row holds is lost and counted, and the run stays on the
`lance.audit` trail.
Compaction and index builds are a bring-your-own job's, on its own compute, committed through `version/create`, which
judges them.

→ [`DURABILITY.md`](DURABILITY.md) · code: `services/maintenance`

## 6. Recovery & drift

- **Recovery:** `restore_table` rolls a dataset to any retained Lance version; the feed records the version each
  write produced.
- **Drift:** a crash between the Lance commit and its row of events owed loses that write's announcement; the
  catalog's commit reconciler (the `catalog-commit-reconcile` timer) reads the version log of each table a door filed a
  commit for, after its mark, and announces every version of the last day that the catalog's database holds no provenance
  row of and whose author it recorded (ADR 0231); the
  `catalog-commit-walk` timer does the same over every claimed table, and counts a version committed past every door.

→ [`LINEAGE.md`](LINEAGE.md), [`DURABILITY.md`](DURABILITY.md)
