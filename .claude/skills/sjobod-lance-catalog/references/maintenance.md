# Maintenance: the policy, the queue and a table's pass

`services/maintenance` and what the catalog's own reclaim doors share with it. The orphan check, the audit, the scan
and the reconciler are `drift-and-orphans.md`.

## Maintenance decides, and rewrites no data

Maintenance lives in `services/maintenance` and DECIDES; it rewrites no data (ADR 0162). It runs version expiry
(`cleanup_old_versions`, tags EXEMPT), trash purge, each table's orphan check and cross-store reconcile, and writes
the DUE LIST: one record per table that needs compacting or an index optimize, a row of `sjobod.maintenance_due` in
the catalog's database (`lakehouse.records.maintenance_due`), deleted with its table's row.

## Read the code first

Reclamation, scheduling and the GC design live in `services/maintenance` itself — read
`services/maintenance/src/maintenance/services/{queue,queue_wire,queue_worker,queue_sampler,tasks,table_pass,orphan_check,orphans,expiry,arrival,store_events,committed_files,due,plan,trash_task,audit,purge,reconcile,drift_sources,drift_findings,drift_report,index_health}.py`
and ADR 0198 with its amendments — plus `packages/lakehouse/src/lakehouse/records/clone_sources.py`, the tag a
registered shallow clone holds on the source version it reads (ADR 0198 §1), which lives in the `lakehouse` library
beside `base_registry`, whose `forget_base_record` releases that tag wherever a clone's base record is forgotten
(`object_endings.end_trashed` included), and `base_refs.py`, the one spelling rule every reader comparing two locations asks.

Read them before changing anything a table's pass, a table's orphan check, the audit, the scan or the reconciler
touches.

## The policy that governs a pass

The per-table/namespace/project POLICY that governs a table's pass is `catalog.schemas.PolicyRequest` (retention,
retain_versions, compact_enabled, interval, target rows), resolved winner-takes-all — the table's own record shadows
the nearest namespace's which shadows the project record, and the winner supplies EVERY field. Whatever it says, a
version is kept until every credential vended while it was current has expired (`vending.ttlSeconds`,
`lakehouse.lancekit.versions`).

Maintenance matches a table and its ancestor namespaces by the uuids `__manifest` and the table rows record
(`maintenance.services.naming.policy_owners`, the row read by `naming.row_at`); a table whose uuid, or an ancestor's,
cannot be read is refused (gate `unidentified`), never maintained under the defaults, since the record it cannot find
may be a legal hold. Every reader of a setting reads it through
`lakehouse.records.maintenance_policies.PolicySettings` (the door's types, so `"false"` reads false).

A policy is a row only the catalog's role writes, each validated by its door, so none is unreadable, and the project
whose policy may govern the table is its bucket's warehouse's, read in the same query
(`lakehouse.records.maintenance_policies.governing_policy`); a policy read the database did not answer decides nothing
and is retried after `retrySeconds`. Any surface showing an effective policy must say which record won; an inherited
value rendered identically to a set one is how nobody can tell what is governing their data. The project-scoped
surface is the console's project page, `frontend/console/src/routes/projects/[project]/+page.svelte`, § Maintenance.

## Every warehouse bucket is maintained

Maintenance covers EVERY warehouse bucket, not a static list: a table's pass runs only on a table in a bucket it
governs, read per task (`table_pass.governs`, by the table name's first segment: a registered warehouse is judged by
its status, so a deactivated warehouse's table is not governed even in a configured bucket; only the estate's own
warehouse, which has no record, falls to `s3_bucket` + `MAINTENANCE_S3_EXTRA_BUCKETS`; a first segment naming no
warehouse is not governed; a catalog database that does not answer decides nothing and the pass is tried again after
`retrySeconds`), and a table's orphan check asks the same `governs`.

The purge's maintained estate (`purge.maintained_roots`) and the release's roots (`trash_release.roots_read`) read the
registry strictly (`warehouse_records.standing_warehouses`): a database that does not answer stops the step, since a
root left out reads its live tables as gone — a bucket is created by an API CALL at runtime, so a config-time list
goes stale by construction. The daily scan's storage walk reads the same registry (`_scannable_buckets`, a deactivated
warehouse's bucket included), reporting an `IncompleteScan` rather than silently narrowing when it is unreadable.
Residual: no multi-warehouse run against REAL object storage yet.

## Work is tasks on a queue

Maintenance is driven by commits (ADR 0198): a table is passed when it changes or its time comes, never on a
whole-estate clock. Its work is tasks on a NATS JetStream work queue (`maintenance.services.queue`): one per subject
on `MAINTENANCE_TASKS` (`maintenance.task.<kind>.<uuid>`; a guarded publish, `Nats-Expected-Last-Subject-Sequence: 0`,
refuses a second while one is queued or in flight), and its times are NATS message schedules on
`MAINTENANCE_SCHEDULES`. The worker (`python -m maintenance.worker`) is maintenance's only process, in a Deployment of
its own (`-maintenance-worker`, two replicas, RollingUpdate, `chart/templates/maintenance.yaml`), and serves nothing
but its probes.

Every worker replica runs a pull worker on the chart's durable consumers, binding to them and creating none, as its
own bus user (`maintenance-worker`) through nats-py, so a running task tells the bus it is still in progress and a
held task carries its schedule header (`maintenance.services.queue`). What a pass emits, the worker signs and writes
as an `owed` row of the catalog's `sjobod.events_owed`, which the catalog's relay verifies and publishes (ADR 0230 §9;
`lakehouse.events.owed_rows`, `maintenance.runtime.collaborators`): maintenance holds no publishing bus user.

## One pass of a table at a time

A worker replica takes one task at a time and heartbeats it every `maintenance.queue.heartbeatSeconds`, so a killed
replica's task goes to another after `ackWaitSeconds`. A replica whose heartbeats the bus stops answering ends itself
before that ack wait runs out (`Worker._tell`), its telemetry flushed only within what the lease leaves
(`Worker._end_process`), as does one whose heartbeat ends by an error nothing expected (`Worker._keep_alive`), one
whose drain ends with a pass still running ends there (`Worker.drain`), each pull has a subscription of its own, and a
pass holds a claim on its table in the MAINTENANCE_CLAIMS bucket that another pass waits out (`Worker._claim`), so two
passes of one table never overlap.

A claim that finds the bucket gone ends the replica's task loop (`TaskQueue.claim`). A replica whose session the bus
ends for good (the signing key scoped to its bus user withdrawn) ends itself and starts again, asking the bus's signer
for a session with its pod's token. A signer that refuses or does not answer a connect is logged once and retried, and
a session near its end, or one that ran out, is asked for again on the same connection (`TaskQueue.connect`).

A pass past twice `maxPassSeconds` ends its replica, and a task that outlived its worker on all `maxDeliver`
deliveries is ended unrun on the one more the consumer allows.

## What a table's pass does

A table's pass (`maintenance.services.table_pass.run_table_pass`) expires the table and each branch once it has
`minVersionsToExpire` (20) reclaimable versions, refreshes its due record, reads its committed files (`vending.md` §
An overwritten file is detected), and schedules its next pass (`next_due`: the earliest a version or a staged manifest
comes due, held to the policy's cadence, never later than `recheckHours` (24) and never sooner than 60 s; a pass that
could not decide, or found the table's history fenced or its policy changed while it ran, is tried again after
`retrySeconds`). A table that holds no committed version (`table_paths.holds_a_version`) is only declared, whatever a
first commit that never landed left under it, and waits for `recheckHours`; a failure its last pass recorded is ended
(`table_pass._clear_failure`), and one that shows no pass keeps showing none. A branch that could not be read and that the
table no longer lists was deleted during the pass: no failure, no vend where the probe finds it gone, and no early next
pass (`table_pass._branch_deleted`); one still listed, or whose listing fails, is the table's failure.

The hourly audit opens no table and queues each table and trashed object that holds neither a schedule nor a queued
task, which bounds a lost announcement or schedule to one firing (`maintenance.services.audit.run_audit`, reading the
trash with `trash.every`); one already released gets no task, which would end holding nothing. The chart's stream Job
reads MAINTENANCE_SCHEDULES back and fails unless it allows message schedules, which nats-server older than 2.12 drops
without a word.

A table's pass also deletes each `_versions/<n>.manifest-<uuid>` a stock writer staged for a version the table already
holds, once it is ten minutes old (`expiry.STAGED_MANIFEST_GRACE`): a commit that lost its version leaves one, Lance's
listing drops the name so `cleanup_old_versions` never does, and the write tier grants no delete. The same step
deletes a detached manifest (`_versions/d<id>.manifest`) once it is an hour old: every catalog commit writes one to
judge its version and deletes it, so one still there belongs to a commit that died between the two, and Lance's
cleanup keeps it (measured on pylance 13.0.0).

The pass's pre-vend probe and its next-pass time count what a pass would reclaim with Lance's own
`explain_cleanup_old_versions`, under the arguments the pass's `cleanup_old_versions` takes, the time asking with the
age a version will then have (`table_pass.versions_due_at`); the catalog's GC preview names the versions by
`catalog.core.version_retention`, since Lance's explanation counts them only.

## When a pass is announced

A table's maintenance run is emitted only when its pass deletes something, or fails (`table_pass._lane_of`).
`table_pass._did_material_work` gates the `expire_versions` emit, and its `lance.audit` record, on
`old_versions_removed` or `base_files_removed`, so a correctly-idle estate records nothing — deliberately, since a
pass after every commit would otherwise flood the lineage events with no-op runs. Consequence for verification: a
dataset produces no maintenance run just by being written and passed; a pass that removed no version and no base file
emits nothing, which is the gate behaving correctly, not a defect.

## The due list

The catalog lists the records on `GET /management/v1/maintenance/due` to a caller holding `can_maintain`; the list is
advisory. Each record carries `jobs`, Lance's own job format (`lance-table-maintenance`'s
`{table, operation, options}`) in the order Lance needs (`maintenance.services.due.due_jobs`): the due indices'
`optimize_indices` (with `num_indices_to_merge` where segments must merge), then `compact`, then an `optimize_indices`
of each index a compaction leaves behind (`LEFT_BEHIND_BY_COMPACTION`: ZoneMap, BloomFilter, RTree, Fm, Json), never a
cleanup. The contract a backend follows is `docs/MAINTENANCE-JOBS.md`; `make maintain-due` is the by-hand backend.

## What the queue tells

The worker counts each task retried, delivered past its first delivery (`maintenance.tasks.redelivered`, a worker's
death included), ended, completed (and its time from claim to ack), each task's wait from its queuing to its first
delivery (`maintenance.tasks.wait`), each store event by how it settled, and each fired schedule the queue refused,
and samples every 15 s each stream's depth and oldest message's age and each durable's undelivered
(`maintenance.queue.waiting`), ack-pending and redelivered counts (`maintenance.services.queue_sampler.sample_queue`,
`maintenance.queue.*`), which the `maintenance` alert group reads: `MaintenanceQueueStalled` pages when tasks wait and
no delivery awaits an ack for ten minutes. Each task's run is a consumer span (`process maintenance.task.<kind>`,
`Worker._traced`) of a trace of its own, linked to the span that queued it, whose context rides the message's headers.

The queue costs 3 to 6 ms a task and its rate is the replica count over the pass time (ADR 0198).

## Store events and announcements

With store events expected, the hourly audit also reads each governed bucket's event configuration and reports each
sending no `s3:ObjectCreated:*` event, counting each bucket once per audit on
`maintenance.store_event_buckets.checked` by outcome (`configured`, `without`, `unknown`;
`maintenance.services.bucket_events`, alerts `MaintenanceBucketWithoutStoreEvents` and
`MaintenanceBucketStoreEventsUnknown`). The write-event lane (`maintenance.arrivalEnabled`): the worker pulls each
commit's announcement on `lineage.events.v1` from a durable consumer of its own, `maintenance-arrival` on LINEAGE,
begun at the events published after it (`Worker.run_arrivals`, `maintenance.services.arrival.Arrivals.hold_task`), and
checks a write's signature before it acts.

An announcement (`maintenance.services.arrival.lane_task`) holds one follow-up pass `commitPassDelaySeconds` (300) out
unless one is held already, so a burst of commits makes one pass; a table's drop (`drop_table`) queues its trash task
instead. One the worker cannot settle is handed back after a growing delay and ended on its `maxDeliver`-th delivery,
each outcome counted on `maintenance.arrivals.settled` (`held`, `covered`, `ignored`, `refused`, `unreadable`,
`retried`, `ended`).

## Compaction and index builds are a bring-your-own job's

Compaction, index builds and index optimize are a bring-your-own job's, committed through `version/create`
(`version-create.md`); `CreateTableIndex` answers 406 naming that path. An erasure's rewrite is a bring-your-own job's
too (ADR 0163, `erasure.md`). The maintain vend tier goes to the maintenance identity only.
`catalog/api/maintenance_mode.py` is read-only maintenance MODE (503 + Retry-After), not this.

## Version reclamation has one owner

A table's version reclamation has ONE owner, maintenance's expiry (each root's `__manifest` is the catalog's,
`warehouses.md`): Lance's commit-path auto-cleanup (`lance.auto_cleanup.*`) deletes inside whichever writer commits,
past a hold and a protected base. No door arms it (the property guard refuses the keys), `version/create` refuses a
commit that does, every committing catalog door disarms the ref first (`core/namespace.disarm_commit_path_cleanup`;
the erasure door every ref, so the job's commits are admitted), the restore door refuses an armed version, and the
table's pass has the catalog delete every such key before its refusal gates, as the backstop for a table nobody
commits on: `POST /management/v1/table/{id}/maintenance/disarm`, at `can_maintain` (ADR 0204).

## The compaction plan has one source

A table's compaction plan has ONE source too, its maintenance policy: Lance plans from `lance.compaction.*` manifest
config whenever a plan names no option (`lance_docs/lance/format/table/table_config.md`), so the property guard
(`core/formats.compaction_config_keys`), `version/create`, the register judge (`table_bases.judge_registered_table`)
and the restore door (`tables.writes.refuse_a_restore_carrying_refused_config`) refuse every such key.

Maintenance sizes by policy, never by a name. The due list plans a compaction at the maintenance policy's
`target_rows_per_fragment`, else Lance's own sizing. A size guessed from a path or a label would be applied silently
forever, so nothing derives one.

## `version/delete` reclaims through cleanup

`version/delete` reclaims through `cleanup_old_versions(versions=[...])`, never the `dir` backend's raw manifest
delete (`maintenance.delete_versions`). Measured on pylance 12.0.0, the raw delete removes every manifest on `{0, -1}`
(describe 200, the table unopenable), and a range ending at latest rolls the table back so the next append mints that
number again. The door refuses any range that reaches the current version (400; ranges are end-exclusive), refuses a
version a tag or a child branch pins (409, naming it), and judges every range before deleting any.

The reclaim also removes data files only those versions referenced, so a version a registered clone reads is kept by
the clone's tag (ADR 0198 §1): this door refuses it as it refuses any tagged version, `maintenance/run` exempts it as
every cleanup exempts a tagged version, and the erasure's verification reports the tag as a `held` surface it never
drops, which the clone's own end releases (`erasure_pins.HELD_BY_A_CLONE`).

## The table's history hold

A ref written during a reclaim is held off by the table's history hold (ADR 0176, `lakehouse.records.history_holds`).
Lance reads tags and branches once per `cleanup_old_versions` (`cleanup.rs:472-511` at v13.0.0); measured on pylance
13.0.0, a tag created mid-cleanup named a deleted version in 20 of 60 races and a branch could not be read in 9 of 60.
So every reclaim (`maintenance/run`, `version/delete`, the erasure verification's step 3, maintenance's expiry pass
while it deletes) and every ref write (`tags/create`, `tags/update`, `branches/create`, the erasure release's branch
re-creation) holds the history, one row of `sjobod.history_holds` a hold, taken behind an advisory lock named by the
table; holders of one kind share it, the other kind is refused 409 code 14 (`DoorTable.history_held`), and a fenced
expiry is `skipped="history_fenced"`, its table's pass tried again after `retrySeconds`
(`table_pass._dataset_due_at`).

A branch create (the create door, the erasure release's re-creation) holds the kind `branch`, which also excludes
another branch create, so two creates of nesting names on one table take turns and each judges a listing no other
create changes (ADR 0179). A hold lapses 15 minutes after its last renewal on the database's clock; a holder renews
every five while its work runs, and maintenance's expiry stops before its data-directory reclaim when its hold was
lost (`Hold.lost`). Pinned by `services/catalog/tests/test_tag_and_branch_failures_carry_their_spec_code.py` and
`tests/integration/test_no_reclaim_deletes_a_version_while_a_ref_is_written.py`.

## Index health is read off the manifest

Maintenance never asks `stats.index_stats`. `index_health.user_indices` reads each index's segments off
`describe_indices()` and each fragment's live rows off its manifest entry (physical rows less its deletion file's
count), which equal `index_stats`' `num_unindexed_rows` and `num_indices` (measured on pylance 13.0.0 on a covering
BTREE, a BTREE after an append, one whose unindexed fragment lost rows to a delete, and an IVF_FLAT after optimizes
and after an append) and read no object. It leaves out a PQ index that covers nothing while the table holds under 256
rows: no optimize can train it yet (pylance 15.0.0).

`index_stats` reads the index's own files under `_indices/`, which maintenance's store session is granted no read on,
since they hold the table's values; and with two segments covering one fragment it commits index migrations, then
crashes the process (measured on pylance 13.0.0). On 15.0.0 it answers for a JSON index too. A JSON index can only be
built on a Binary/LargeBinary column holding real JSONB: raw JSON text bytes fail `InvalidJsonb` at `json.rs:456`, and
a string column is refused outright at `json.rs:726`.

## lance-ray's distributed compaction

`lance_ray.compact_files` does not compact: an upstream defect of the distributed path alone. It matters to a
bring-your-own rewrite job: measured on lance-ray 0.5.0 + pylance 10.0.0, a distributed compaction of 4 fragments
reports `compaction did not reduce fragments: 4->4`, while a distributed WRITE, INDEX and EVOLVE on the same cluster
pass. On the same shape — 64 rows in 4 fragments of 16, `data_storage_version="2.2"`, `enable_stable_row_ids=True`,
evolved with `add_columns`, then `target_rows_per_fragment=32` — NATIVE `dataset.optimize.compact_files` reduces 4 → 2.

Same dataset shape, same option, opposite result, so Lance is not the defect. The job's call matches lance-ray 0.5.0's
signature (`compact_files(uri, *, compaction_options, num_workers, storage_options, ...)`), so it is not misuse
either. The result is the same on lance-ray 0.5.0 + pylance 13.0.0. Nothing tracks the upstream fix, and the lakehouse
runs no Ray job of its own (ADR 0155), so no Sjöbod suite exercises it.

## How maintenance names a dataset

Maintenance names a dataset by `__manifest` alone (`maintenance.services.naming.TableIds.table_of`): the row whose
location it is, or whose table it is a branch of. It parses no name out of a path and reads no `lineage.dataset_id`
stamp. A dataset no row names is refused `unnamed` by its table's pass (`table_pass._unnamed`: reported by its
location, never expired or vended), checked by no orphan check (`unnamed`), and reported by the reconciler as an
`UnregisteredDataset` by location.
