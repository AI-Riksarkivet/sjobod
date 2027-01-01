# The audit, the scan, the reconciler and the orphan check

What compares the stores with each other, and what may be deleted as nobody's.

## Check the trash before touching bytes

Check the trash before touching bytes, also when you are "only looking". A table holding versions far older than the
retention that no pass reclaims is almost always excluded on purpose: a recoverably-dropped table (its
`sjobod.governed_objects` row has `dropped_at`) is frozen until undrop or purge, because maintenance may not rewrite
bytes someone can still restore, so its pass ends unrun (`maintenance_task_table_trashed`). Diagnosing that by
hand-running `cleanup_old_versions(older_than=7d)` on one of them is the destructive call the exclusion exists to
prevent: it destroys time travel on an object that is still restorable.

Tags are not the check; the trash is. Every maintenance writer reads the trash itself, from the catalog's database on
maintenance's own credential (`Database.read_blocking`); a read the database does not answer decides nothing and the
pass retries. A table's pass asks `trash.keeps` by the task's uuid before it opens anything, and a table the trash
keeps gets no pass and no next time, its branches with it (`table_pass.run_table_pass`, ended `trashed`), its own
trash task deciding what follows.

A table's orphan check asks the same `trash.keeps` before it opens anything, and a trashed table is checked no more,
so the check never deletes from a trashed table. The vend door's describe is not this gate: a Lance commit is a
put-if-not-exists on the store, so a writer holding any credential could commit.

## The audit and the scan

The reconciler reports cross-store drift and deletes nothing until its report runs clean. It runs as two tasks of its
own (`maintenance.services.audit`), each a NATS message schedule the worker asserts at its start and every 15 minutes,
so a purged schedules stream heals: the hourly AUDIT (`maintenance.queue.auditSchedule`, `@hourly`) walks no storage,
so it opens no table and lists no bucket, and the daily SCAN (`scanSchedule`, `0 30 0 * * *`, a six-field cron:
nats-server 2.15.4 refuses a five-field one) adds the storage walk (discovery: `unregistered_datasets`,
`absent_datasets` and the walk's own `incomplete` notes), then the trash purge that report certifies.

The purge's gate (`purge.report_is_clean`) is the drift report alone: no gating finding, no category unavailable but
those that judge only grants (`UNREAD_BY_THE_PURGE`), no source incomplete, and storage walked (the hourly audit's
report is refused). What is inside a live table, its unreferenced files, is no part of it: it changes nothing about
which bytes the purge deletes. The audit also holds an orphan check, a jittered time within a day out, for every live
table holding neither a check's schedule nor a queued check. Each runs once per firing, on one replica whatever the
replica count: its schedule fires on a subject of its own, and the queue holds one task per subject.

The two share one claim (`queue_worker._claim_key`, `reconcile`), since each repairs the estate from a report of its
own: they never run at once, and the scan fires off the hour so it rarely waits. Maintenance runs no fixed timer; the
estate's nine are the catalog's (`catalog.services.timer_windows`, `catalog.api.timers`).

## A record written during a sweep is never treated as missing

A record written during a sweep is never treated as missing: `drift_sources.load_sources` reads in the order the doors
write. The projects and warehouses come first (the warehouses name the roots scanned and judge
`unreachable_namespaces`), then the manifests, then the grant census and the bucket listing. Then it waits until every
transaction open on the server when the census was read has ended (`_settled`: its own xid as the horizon, since a
read-only snapshot's `xmax` does not cover an open transaction holding the newest id), bounded by the catalog's
request deadline (`MAINTENANCE_CATALOG_REQUEST_DEADLINE_S`, from `catalog.requestDeadlineSeconds`), and only then
reads the rows the evidence is subtracted from.

Past the bound, the row-derived categories are unavailable. `ghost_tables` subtracts from every table row's uuid
(trashed and mid-create included), as the catalog's revoke judges (`grant_reconcile.row_refusal`); `ghost_namespaces`
subtracts from every uuid the indexes of the roots read after the census record and from every namespace row that
keeps its grants (in the trash, or owing a step), the rows read once and then the indexes, a candidate list the
catalog's door judges again under its claim (`drift_sources._read_standing_namespaces`; an unreadable root or a namespace
carrying no uuid makes it unavailable, which does not gate the purge, `purge.UNREAD_BY_THE_PURGE`), and a namespace
whose create is still being settled is kept by the catalog, which reads its filing; `unreferenced_projects` counts
only projects standing both before the census and after, and `unlinked_objects` only the tables and namespaces that
stood under one name on both sides of it with no step owed after it.

A bucket younger than the deadline that `orphan_buckets` would otherwise name (claimed by no row, and not the platform's
own) is left to the next sweep as an `incomplete` note, since a warehouse create provisions its bucket before its row's
transaction begins. Every warehouse create is a request to that door, the Sjöbod operator's included, so a row commits
within the deadline or not at all.

## A location is compared as the path it decodes to

The storage walk (`drift_findings._trashed_keys`) and the trash purge compare a row's location as the path it decodes to
(`base_refs.decoded_path`): a row holds the location `describe_table` answered, which percent-encodes a registered
location (`…/r%C3%A4ksm%C3%B6rg%C3%A5s`), while discovery lists the decoded directory the store keeps (`…/räksmörgås`)
and an event names the encoded one. Every other maintenance reader of a location the catalog records reads it the same
way.

A location maintenance holds is a store key, compared as listed: discovery's, the `__manifest`'s, and a table task's,
whose pass finds the table's row at the task's location (the row's own path, or a write event's `dataSource` URL;
`maintenance.services.naming.row_at`, and `StoreEvents` and `Arrivals` read the row holding a store key or an
announced location the same way, `table_rows.at_path`) and then holds that location as Lance opens it, a `%` of its
key escaped (`table_pass.held_location`), so its table id, policy, cadence stamp and vend check are every reader's
own; a call to the store itself takes the place literally (`lakehouse.table_paths.store_place`). A location the
catalog recorded is a URL, read once as the key it decodes to. That covers:

- the purge, which reclaims a trashed table under the key its row's location decodes to and the `.lance-reserved`
  marker pylance 13 writes under the spelling, both from `lakehouse.table_paths.spellings`, deleting by key
  (`lakehouse.storage.stored_objects.list_under`/`delete_objects`, no directory marker written) with `_versions/` last
  (measured over moto: `…$r%C3%A4…/.lance-reserved` beside data at `…$räksmörgås/`);
- the reconciler's trash set and the location the vend door answers (`credentials`); a table's policy is found by its
  uuid and its namespaces' uuids (`maintenance_policies.governing_policy`), never by a path;
- the tombstone probe (`purge.objects_held`), and the compaction gate's root probe.

The purge deletes everything under the table's root by key, its own branches' `tree/` with it; a trashed table a
registered clone reads keeps its bytes, since the catalog vends no session to delete them while the clone's tag stands
on it (`trash_reclaim.clone_refusal`, ADR 0198 §1). On a local `file://` root pyarrow decodes the URL itself, so only
an S3 store shows a reader that compares spellings.

## A table's orphan check

`deregister` keeps bytes ON PURPOSE (external data); `drop` removes them. Neither leaves Lance orphans — but
partially-failed writes and unpurged buckets do. Each table's orphan check finds them (ADR 0198): a task of its own
per table (`maintenance.task.orphans.<uuid>`, `services/orphan_check.py`) that takes its table's claim
(`table.<uuid>`, so never beside its pass), applies the pass's guards (the row at the location holds the task's uuid,
`trash.keeps`, `governs`, a `__manifest` row), scans the main dataset (`orphans.scan_dataset`, with an age cut: a file
not surely before the scan began reading is no finding), deletes the stranded `_transactions/` and `_deletions/` files
the store's clock puts past `maintenance.orphanCheck.unreferencedGraceSeconds` (7 days, Lance's own grace for an
unverified file) under the table's maintain-tier vend, unless the table's policy keeps its whole history
(`orphan_check._delete_aged`), logs one `maintenance_orphan_check` line and counts `maintenance.orphans.checks` by
`lance.maintenance.outcome`, `maintenance.orphans.removed` and `maintenance.orphans.stranded` (files past their grace
the check could not delete, the catalog having withheld the vend; a file within its grace counts nowhere, nor does one
of a table dropped, deregistered or renamed during its check, logged `maintenance_table_changed_mid_pass`). Its next
check rides the schedule's body (`Task.interval_hours`):

- stranded or undecided -> a day;
- every stranded file deleted (`reclaimed`), clean, no version committed yet or only Lance-reclaimable -> twice its
  interval up to `maintenance.orphanCheck.ceilingDays` (30);
- excluded (a branch, MemWAL, an unsupported flag, files through a base, past 500 versions,
  `orphans._MAX_REFERENCED_FILES` referenced or `_MAX_LISTED_FILES` listed files) or an ungoverned bucket -> the
  ceiling;
- trashed or gone -> none;
- a failed read raises, so the worker retries.

Its bound is its own (`orphanCheck.maxSeconds`, `Worker`'s `max_seconds_by_kind`). A table's pass holds its first
check a day out (`TaskQueue.schedule_first`, refused while one is held; the audit holds a missing one the same way).

## File classes that look like orphans and are not

Three Lance file classes look like orphans and are not. A scan that names any of them would drive a reclaimer into
live data, and the layout doc does not say so: `_refs/tags/*.json` are TAGS, which PIN versions
(`cleanup_old_versions` exempts tagged versions for that reason); `.lance-reserved` is a structural marker; and a
large binary column's bytes live in `data/<data-file-stem>/*.blob`, a SIDECAR that `data_files()` does not name.
Conversely `_transactions/ *.txn` and `_deletions/` files ABOVE the listing floor (the earliest retained manifest)
accumulate forever: `cleanup_old_versions` lists those two directories only up to the floor.

`data/` and `_indices/` are listed past it (lance #8944 for `data/`, pylance 13.0.0), so an unreferenced data or index
file is Lance's own to reclaim once it is 7 days old; `orphans._LISTED_PAST_THE_FLOOR_KINDS` classifies by that, and
the orphan check deletes only the floor-bound kinds, past their grace. The cost of lance #8944: a vended-credential
writer that stages fragments and commits more than 7 days later loses them to the `cleanup_old_versions` a table's
pass runs.

## A table's data directories

**Lance's cleanup leaves every non-root base alone, so maintenance reclaims a table's data directories itself**
([[LH-286]], `maintenance.services.base_reclaim`). `cleanup_old_versions` is ROOT-SCOPED: measured on pylance 13.0.0,
after an overwrite of a table whose fragments sit on a data base,
`cleanup_old_versions(older_than=0, delete_unverified=True)` removed every superseded version and none of the base's
files (against `lance_docs/lance/guide/read_and_write.md:1497-1499`). The same root-scoping is what makes cleanup SAFE
on a shallow clone (see `SUPPORTED_FOR_GC`).

A data base is its tables' storage on the estate's store, reached under the catalog's own identity like a root (owner,
2026-10-24: Lance's default, "every base inherits the unscoped options", `lance_docs/lance/guide/object_store.md` §
Per-Base Configuration); no base holds a credential of its own, so the native doors read it and the vend is direct.

The expiry pass, after `cleanup_old_versions`, lists each directory the table's base record names as a `data` entry (a
plain base, never a dataset root) and its manifest declares (the vend covers no other, and a create that lost its race
leaves one the winner's manifest does not declare, kept until the table ends), subtracts every file any retained
version of main or any branch references (a branch inherits the base under the same id and appends into the same
directory, measured), and deletes what is left once it is older than Lance's unverified-file age, 7 days
(`lance_docs/lance/guide/read_and_write.md:1633-1640`). In a directory another base record needs
(`base_registry.needed_elsewhere`) it deletes nothing, and logs `maintenance_data_directory_left`. It signs with the
maintain-tier vend, which gets delete on the table's own data directories (`vending.VendableBases`), and the probe asks
for that vend when a stranded file is past the age, so a table overwritten once still reclaims.

A deleted row's bytes stay in its base fragment behind a deletion vector; the pass reports such fragments
(`maintenance.base_fragments.holding_deleted_rows`) and the compaction gate keeps refusing the table, since
`CompactionOptions` has no `target_bases` and a rewrite would move the rows into the root (owner, 2026-10-24).

The trash purge deletes a dropped table's data directories after its root and before the catalog forgets its base
record, and so does every catalog door that ends a table with its bytes. The rule stands in
`lakehouse.records.data_directories` (`directories_to_end`: each `data` entry on a plain base whose
`sjobod.data_directories` row names the table's uuid), and `catalog.services.directory_endings.decide` applies it once
the table cannot come back: the row claims each directory its record names and no other table's row overlaps, and each
one that another row holds or another record needs is struck from the record and logged as
`data_directory_left_to_its_holder`. It runs when a drop is released (`trash_reclaim._release`, in the transaction that
sets `released_at`), when a table without data is destroyed (`tables.destroy.empty_the_place`, in the request and for
its owed step), and when a warehouse's delete ends bytes: for a trashed table before its row ends
(`warehouse_removal.forget_trashed`), and right before the bucket is emptied, a missing one included, for every base
record in it that no table's row holds (`kept_directories.end_all`): that of a table the cascade detached, one
deregistered or kept earlier, and one no uuid identifies.

**A delete in a data directory lists first, and then asks before each request to the store whether the table's row
still stands** (`data_directories.require_standing`). Once the row has ended, another table may claim the directory and
write there. What it writes is in no earlier listing, since Lance names each data file by a UUID
(`lance_docs/lance/format/table/layout.md` § Data Files), so the listing and the question together keep it.

`end_all` gives such a record a row that owes a `deregister` and holds the directories, so that no table is registered
over one while its files go, and renews it where the others ask. A failed purge ends that row and keeps the record, and
the timer does so for one that stopped. A row that already stands at the location of a record naming data directories
refuses the purge (409, or the partial 503 once something landed) before the bucket goes: the timer settles the step it
owes, and the purge is sent again.

A delete keeping its bucket keeps the directories and the base records that name them, except a finally dropped table's
whose bucket is missing, since no purge of it follows. A create's undo, in its request and in the timer's
(`name_steps`), deletes the directories the create made, which no other record can name. A register claims the data
directories its table's kept record already names (`table_bases.entries_for_registration`), so a table registered again
holds them. Pinned by `tests/integration/test_a_data_bases_bytes_are_reclaimed.py`.
