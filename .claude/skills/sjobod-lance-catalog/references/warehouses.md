# Warehouses and their buckets

A warehouse's row, its races, its bucket, its delete, and the `__manifest` index at each root.

## The rows of projects and warehouses

Project registry, warehouse registry (each warehouse holding its bucket's claim), the declared-grant ledger: rows of
`sjobod.projects`, `sjobod.warehouses` and `sjobod.declared_grants` in the catalog's database
(`lakehouse.records.project_records.ProjectRow`, `lakehouse.records.warehouse_records.WarehouseRow`,
`catalog.core.rows.DeclaredGrantRow`; revision 0005; their keys compare by code point, `COLLATE "C"`, revision 0006;
the delete's attempt and lease, revision 0014; a create's claim, revision 0030; a create's hold on a warehouse's own
row, revision 0031).

## Two creates of one warehouse

Their races are the database's (ADR 0230 §1, §10): a warehouse's id and its bucket are unique, a row deleted with its
bytes kept among them, and a create first holds the id's row before it touches the store: where no row holds the id or
the bucket it files a claim on both, a row that does not stand (`deleted_at` set, `claim_attempt` and `claim_since`
set together, the check `warehouses_claim`), and on a warehouse that stands or is kept deleted it holds that row
(`held_by` and `held_since` set together, never on a claim nor on a row a delete has marked, the check
`warehouses_held`), so of two creates naming either the second meets the first's and is refused 409 code 2, leaving no
row, tuple or catalog row
(`services/catalog/tests/test_writes_racing_on_a_project_or_warehouse_are_decided_by_the_database.py`).

Only the create whose attempt holds the row touches the store, so another create of the same warehouse is answered 409
code 14 before any store call and withdraws nothing, and sent again answers the warehouse once the holder has made it.
A warehouse's delete is refused 409 code 14 while a create holds its row, so no purge frees the bucket for another
project's warehouse between a revive's or re-POST's read of the row and its mark.

Every refusal the row decides is raised before the hold commits, and once it commits the create converges (the write
clears the hold) or withdraws it. A hold is kept for a request's lease: past it the next create of the warehouse takes
it over as its own (a claim's endpoint and git's claim the taker's), judging the bucket by its mark, the
`catalog-owed-steps` timer withdraws it (deleting a claim, clearing a warehouse row's hold and nothing else), and a
holder whose hold lapsed under it writes nothing and is answered 409 code 14, so a create stopped after its hold
committed refuses its warehouse's delete for at most the lease and one tick.

No reader of standing warehouses, `_bucket_held`, a policy's holding project or the release of git's marks counts a
claim.

## A create against a delete

A create holds its project's row `FOR SHARE` and a project's delete marks its row before it reads the warehouses
naming it, so neither outruns the other. A warehouse's delete plans twice (`warehouse_delete.carry_out`): once
before it marks its row (`deleting_by`), so that one the first plan refuses never marks the warehouse, and once under the
mark, since a create or a rename may have finished in between. It acts on the second plan only. Every create, register
and rename refuses a marked row (409 code 14), and the delete's end acts only on the row it marked. A delete that is
refused or fails under its mark, before its first step, takes back the mark it set itself and leaves one an earlier
attempt set.

A project's or warehouse's mark lands only on the row its delete read, unchanged in `protected` and `managed_by`, and
a marked row takes no status, protection or adoption write (`_updated` in both services answers 409 code 14). A
create's grants are taken back by `catalog.services.granted_creates` (inside its transaction when the grant fails,
under the id's advisory lock and only while no row of the id stands when the commit is refused), so no failed create
takes back another's.

## Field changes and seeding

Every field change is one `UPDATE` of the fields it names, so a re-POST never reverts a concurrent deactivation or
arming. A row is typed by its columns and checks, so none is unreadable. A test arranges a row with `tests/seeding.py`
(`put_project`, `put_warehouse`). A table's or namespace's trash (dropped, deadline, the step a drop, undrop or
release still owes) is columns of its own row in `sjobod.governed_objects`, beside its protection and, for a table,
its location (`claimed_path`). |

## A warehouse's root is read once per request

A warehouse's root is read once per request and never cached across requests (`dependencies._resolve_warehouse_root`
keeps it on `request.state`): its record and status are read live, so a deactivation or a delete is in force from the
next request on every replica, and no control event evicts anything. The chart couples no catalog replica count to
`catalog.controlEmit`.

## Deactivate

`deactivate` = offboarding step one (quarantine; every operation on a name whose first segment is the warehouse is
403, but a revoke).

## The reserved bucket

The warehouse route over the reserved bucket is refused: `POST /management/v1/warehouses {bucket: lance-catalog}`
answers 400 "bucket 'lance-catalog' is reserved platform storage …" (`catalog/api/v1/endpoints/warehouses.py`,
`settings.reserved_bucket_set`). The reason is the disclosure the claim would create: an estate admin's `adopt_bucket`
takes over an unmarked existing bucket (`provision_bucket` admits a standing bucket only under its warehouse's mark,
the bucket tag `sjobod.warehouse`), so the claim would make that project the bucket's owner, and let a later
project-policy set govern every tenant's data in the shared catalog bucket.

The reservation is `reserved_bucket_set` (`catalog/core/config.py` — the catalog root, the control/registry root,
every approved multi-base data bucket, and `LANCE_RESERVED_BUCKETS`), and the warehouse create refuses it
(`warehouses.py`); a project's policy governs the warehouses its rows name, so with that refusal none reaches platform
storage. A dataset in platform storage that needs retention or protection gets a platform-level mechanism or moves
into a tenant warehouse, never a warehouse over the reserved bucket.

## A bucket that tables have a base in

A create that files a claim refuses a bucket that an approved external blob base lies in, or a recorded `external_blob` or
`data` base (`warehouses._refuse_a_bucket_of_bases`, `base_registry.records_with_a_base_in`): 400 code 13, as for a reserved
bucket, `adopt_bucket` and git's create included. The answer names no table; the log line
`warehouse_refused_bucket_of_bases` does. A re-sent create of a warehouse that stands, or a revive, is not asked. A base
recorded while the create is under way is refused at the doors instead (`vending.md` § External blob bases). Pinned by
`services/catalog/tests/test_a_warehouse_takes_only_a_bucket_marked_for_it.py` and, for the race,
`test_a_clone_follows_the_locks_of_what_it_reads.py`.

## A warehouse where a lock lies

Its delete asks `can_release_place` on the warehouse (on the project once a delete of it has begun, since the link to the
project may be gone) and is refused 409 code 3 without it. A lock lies there also on files in its bucket that a table left. The
locks go from the namespace names after the tables have ended, so that each ending keeps them on the files; for a table that only
the timer will end, `ended_sources.keep_its_locks` does so first. Under a lock, a table without a uuid keeps the refusal for
everybody. Pinned by `services/catalog/tests/test_a_clone_follows_the_locks_of_what_it_reads.py`.

## A warehouse cascade revokes a grant only once its object is gone

A cascade revokes a grant only once its object is gone. The warehouse door's `?cascade=true` first enumerates every
namespace directly under the warehouse's name, with its subtree, and holds it to its protection (`force` turns those
locks as it turns the warehouse's), and selects its own trash (`warehouses.trash_owned_by`: every trashed row whose
`dropped_as` begins with the warehouse's id, `trash.under`, so a sibling's on a shared bucket is never among them), so
a refusal changes nothing. It ends that trash FIRST, so a re-issue selects the same rows: each trashed object's
grants, then, where a table's bytes go too, its data directories and its base record, then its row (which holds a
table's location and data directories) and its policy. Then, one namespace at a time, it detaches every table with
`deregister_table` (the bytes and the base record stay; `purge_bucket` ends them after the walks), drops the namespaces
deepest first (the `dir` drop is Restrict whatever `behavior` says), and only then ends what each object held, children
first, through `object_grants.end_removed_subtree`: its control-root records, then its policy and contract rows, then
its grants.

The grants go last because the `child` edge each object left on its parent is what finds it again: a re-issue lists
only what still stands, so the walk follows the edges as well as the catalog's listing. Of the tables only an edge
names, it ends one that has no row and one whose row owes its `deregister`, which an earlier failed attempt left. Any
other table with a row stays as it is (`objects.staying_among`, one query): a create or a rename may be at work on it.

An object the trash keeps stays too, with its records and grants: for its undrop, or, for a table a destroying drop
left to the purge, until its release and end. Of the tables it listed it ends only those it removed itself, each under
its own mark on the table's row (`drops-and-trash.md` § A cascade removes each table as its own door does): one a
rename carried out before its turn keeps its grants.

The namespace door's destroyed cascade (`catalog.services.namespace_subtrees.destroy_subtree`, a generator) announces
each table on `lineage.events.v1` as it goes and ends the subtree through the same walk, as do its Restrict, Skip and
Overwrite paths.

## A cascade that fails part-way

A part-way failure answers 503 `PartiallyAppliedError` naming `namespaces_dropped` (nested ones included),
`tables_removed`, `trash_ended`, `objects_purged` and `tuples_revoked`, which counts each revoke as it lands and a
partly revoked object's removed tuples through `fga_writes.RevokeInterruptedError`; re-issuing the call finishes it. A
guard's refusal (a spec error answered 4xx, `warehouse_delete._a_refusal`) raised before any step landed answers as
itself and takes back the mark its delete set, since a guard refuses before its step writes; a store's or OpenFGA's
failure is partial even with nothing counted, since the step it stopped may have landed. The end of a trashed table
counts as landed from its beginning (`_Landed.ending_begun`): its files, its base record or a clone's tags go before
its row, and once the mark is taken back an undrop would give the table back without them.

A destroyed table's base record is keyed by its location, which nothing names once the table is gone, so a failure
between its drop and the record's release leaves it; the table's row, keyed by its uuid, stays marked residue until
the purge ends it, and a warehouse delete's table that stopped owing its deregister is settled by the catalog's timer.
Pinned by `tests/integration/test_a_warehouse_cascade_revokes_a_grant_only_once_its_object_is_gone.py`,
`tests/integration/test_a_namespace_cascade_revokes_a_grant_only_once_its_object_is_gone.py` and
`services/catalog/tests/test_a_warehouse_delete_ends_only_its_own_trash.py`.

## A purge empties a bucket only one warehouse names

**A purge empties a bucket only one warehouse names.** A bucket backs one warehouse, by the registry's unique
constraint (ADR 0230 §1), so no sibling shares the bucket it empties, and `?purge_bucket=true` refuses the reserved
platform buckets before the cascade. In the data bases, which warehouses do share, it deletes only the directories that
go with its own tables (`drift-and-orphans.md` § A table's data directories).

## The one request that deletes bytes

The one delete left in a request is the warehouse door's `?purge_bucket=true`, which empties the bucket, deletes what
its tables kept in other buckets and answers `objects_purged` for both; a warehouse delete that keeps its bucket refuses
409 (`BytesAwaitingPurgeError`, `holds` naming them) while a destroyed table's bytes wait there, since it would end
their rows and maintenance reads no deleted warehouse's bucket (`warehouse_delete._require_no_bytes_awaiting_the_purge`).

## A table its bucket lost

A table its bucket lost is deleted with the warehouse from the catalog's own records. The delete asks the store with
one listing whether the bucket exists (`warehouses.bucket_is_missing`: only `NoSuchBucket` counts, an outage or a
refusal raises), in each of its two plans, so a bucket made again between them is handled as one made again before the
delete. One plan (`warehouse_delete._plan_the_delete`) serves a missing bucket, a bucket made again empty and an
ordinary one: it reads the index through a connection opened afresh, and
`warehouse_removal.lost_tables` names each table row the index does not.

A plain delete is refused 409 naming them, or only the namespaces the index lists when there are any; a cascade ends
each under its own `deregister` step (`end_lost_table`), and `_require_no_table_left` asks the rows again in the
transaction that ends the warehouse's row. A row that owes a step is neither named nor ended: the `catalog-owed-steps`
timer (`api/name_steps.py`) ends it once the warehouse is deleted. A rename is the exception. Within the request lease it
refuses the delete (`drops-and-trash.md` § What arrives under a fence is refused). Past it, a table that has neither its
old name nor its new one counts as lost, since the timer cannot finish it once the namespaces are gone, and
`end_lost_table` takes its step over. A clone outside refuses only a purge of a bucket that
exists. An empty lost namespace is known by its uuid only (`object_grants.namespaces_beneath`).

## What a stopped request left in a missing bucket

What a stopped request left in a missing bucket is still settled. The relay, a door's own takeover and the timer read
a name through `Resolver.unless_bucket_missing`: once the store itself says the bucket does not exist, a filed end (a
drop, a deregister, a tag's or branch's delete) is judged landed and a filed create or change not. `Unregistered` asks
the table's row alone, in every bucket. An outage or a refusal still raises.

## Reclaiming `__manifest`

`__manifest` is the catalog's to reclaim, and its connections are why (ADR 0185). Every namespace operation rewrites a
root's index whole as a new version, and the backend's rewrite skips `lance.auto_cleanup.*`, so nothing but the
`catalog-manifest-reclaim` timer (`catalog.api.manifest_reclaim`) bounds it: Lance's own `cleanup_old_versions`, on the
catalog's root and every registered warehouse's, of the versions replaced longer than
`catalog.manifestReclaim.retainSeconds` ago. Never by a version's own age, and never while the newest names a missing file:
the version before is then the only whole list. A root it keeps failing on pages (`CatalogManifestReclaimFailing`, counted on
`catalog.manifest_reclaim.failed`, whose log line names the root). Maintenance never touches it: a pass runs on a
table a row holds, and `discovery` skips `__` directories.

A `dir` connection reloads by probing only the version after the one it holds (lance v13.0.0
`DatasetConsistencyWrapper::reload`), so a reclaim that removed that successor would leave the connection answering
`InternalError` for good (measured); that is why `NamespaceConnections` builds a connection again once it is a quarter
of the retention old. Never run a cleanup on an index with a shorter `older_than` than the chart's retention, and
never by hand on a live root.

## A `__manifest` version that names a deleted file

When the store's answer to a `__manifest` commit is late or lost, the `dir` backend may delete the data file of a version
that landed, and no name of the root resolves (`lance_docs/PROVENANCE.md`). The version may read whole until the store
carries out that delete, so a door whose change of the index failed never takes what the index then shows for proof that it
landed: it answers the error and leaves its step owed. The `catalog-owed-steps` tick looks for such a version at every root, after the
steps of locks and before every other step (`catalog.api.manifest_mend`, `catalog.services.manifest_mend.mend`), and starts on
no further root after 10 s: where the store answers 404 for a data file the newest version names, or an index of it lacks
files, it commits the rows of the version before as exactly the next version. A store that does not
answer, or a writer that commits first, leaves the index as it is. Not `restore()`, which lands after whatever a rival
committed and so undoes it. Counted on `catalog.manifest_mend.undone` (`CatalogManifestVersionUndone`).

The undone change may have been settled already, and then the rows are right and the list is not. So before that commit
`mend` compares the version before with every table row beneath the root that owes nothing, and hands the timer a step: a dropped
table or namespace that is listed owes its `drop` again (`trashing.owe_drop_again`), and a standing table that is not listed
owes a `rename` marked `undoing`, which registers its name at the row's location (`name_steps._undo`), so the uuid, the grants
and the locks stay. Before the commit, because a process that dies in between leaves an index that the next tick repairs, and
after it nothing shows what was missed. Not recovered: a namespace's create or undrop (its row holds no name) and a deregister
(no row).

One version of `__manifest` adds or removes one name (pylance 15.0.0, `rewrite_manifest`; a catalog rename is two versions), so
`mend` owes a step on one row at most, and only where that row can be the undone change: a standing table whose location no name
lists, whose name is free, whose namespace is listed and whose files are there; a drop, where the undone version lists fewer names,
marked no more than the lease and five minutes before the version that comes back. Anything else came from a restore: the listed name may be a table's only one, or
what holds the purge back (`purge.still_registered`), so nothing is owed and one ERROR `index_and_rows_differ` carries the count
and the first five names. Never add a step here that takes a name from a standing table. Pinned by
`services/catalog/tests/test_each_roots_namespace_index_keeps_a_bounded_history.py`.

## The `dir` backend's settings

The catalog sets `dir_listing_enabled=false`, so a table is a row of its root's `__manifest` and nothing else: left
on, the backend also reads every `<name>.lance` directory at a root as a table of the root namespace (measured on
pylance 13.0.0). It sets `inline_optimization_enabled=false`: the spec's three indexes cost store requests on every
create and describe at estate scale (measured over moto).
