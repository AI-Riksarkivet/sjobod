# A table's row and its owed steps

Create, declare, register, rename and deregister: the row in `sjobod.governed_objects` that holds a table's location,
the step a door owes on it, and the timer `catalog-owed-steps` that settles a stopped one. Drops are
`drops-and-trash.md`.

## Create, declare and register write the row

Create, declare and register write the table's row (`table_claims.claim`, owing `create` or `register`; a create into
a table an earlier request declared, or a version committed to one still owing its create, `DoorTable._finalize`,
takes the declared row, `take_declared`, and never drops its name; one that names inputs takes only the row whose locks were
judged); the row stands through a recoverable drop and both
undrops, and a deregister, a destructive drop of a table only declared, and the trash's end delete it (a destructive
drop of a table holding files leaves it, marked residue, for the purge), with the table's `sjobod.data_directories`
rows.

## One table per place

One table per place: a claim takes `pg_advisory_xact_lock` on every prefix of each path it claims, sorted, then
refuses (`catalog.services.table_rows.LocationHeldError`) a location equal to another table's in either spelling,
containing one, or beneath one, data directories included; two overlapping claims at once hold one and refuse the
other, and one that waits past the bound answers 409 code 14.

## Where the catalog puts a table

A table the catalog makes lives at `<namespace root>/<table uuid>` (ADR 0173 §5), the namespace root being the root of
the warehouse its name's first segment names (`NamespaceRootDep`; CONTEXT.md's `<warehouse root>/<table uuid>`), the
catalog's own root for the estate's warehouse. Create and declare run the `dir` catalog's own DeclareTable steps with
the catalog choosing the location (`tables.creation.declare_table`): mint the uuid and write the table's row holding
the location (owing `create`) before any backend call, write `.lance-reserved` there, then record the `__manifest` row
through RegisterTable's relative location, which answers `is_only_declared` until data lands (measured on pylance
13.0.0).

The backend's own DeclareTable refuses every location but its `<hash>_<object_id>`, so the catalog never calls it; a
declare naming a location is refused 400, a table id of fewer than three segments 400 (a table lies in a namespace of
a warehouse; `dir` resolves a root-level one by `<name>.lance`, never by its row), and create and declare `properties`
are kept nowhere (RegisterTable keeps none, `spec.yaml:2719-2724`; create still stamps them on the schema metadata).
So no name reaches a vended prefix.

A REGISTERED table keeps its registrar's location, which `describe_table` answers percent-encoded; every vend
(`vending.split_s3_location`) and every catalog read and write of a table object (`table_objects.dataset_fs`,
`object_store_path`, so `version/create` too) uses the key it decodes to once, and so does a destructive drop: the
table door and the namespace cascade judge the bytes, remove the row with DeregisterTable and delete under the decoded
key and the spelling themselves (`tables.destroy.destroy_table`), since the backend's own drop deletes where
`Path::join` percent-encodes the location.

The register door refuses a location in a uuid-spelled directory directly under the namespace root
(`identifiers.is_spelled_as_a_uuid`): that is the catalog's layout. Pinned by
`tests/integration/test_warehouse_routing.py`,
`services/catalog/tests/test_a_stock_client_opens_on_the_vended_credential.py` and
`tests/integration/test_a_planted_base_is_refused_and_freezes_nothing.py`.

## Drop, deregister and rename act on the resolved table

A destructive drop or cascade refuses 409 while another table's row holds the location
(`table_claims.require_no_other_holder`). A door acts on the table its name resolved to (ADR 0173 §7): the drop,
deregister and rename doors take `ResolvedTableDep` (`catalog.api.dependencies.get_resolved_table`, solved once per
request: `table_claims.resolve`, blocking and asked through `run_in_threadpool`, reads `__manifest` once and the row
at that location, `ResolvedTable.claim`, whose uuid is the table's, ADR 0173) and never describe the name again. Each
marks its step on the row at the revision it read before its backend call: a deregister owes `deregister`
(`table_claims.mark`, which refuses a protected table unless forced in the statement that marks it, for the warehouse
delete and a rename too), and a drop marks the row dropped in the statement that judges its protection
(`trashing.mark_dropped`, owing `drop` until its detach is confirmed).

A rename landing after the door's read answers the door 409 code 14 ("it changed while this request was being
served"), one landing after the mark answers 409 itself, and a row that is dropped answers every door 409. A
deregister of a table an undrop past its lease restored settles that undrop on the row first and then resolves the
name again before its mark, since settling moves the row's revision (`retirement.settle_a_restored_table`).

A deregister that stops is settled by the timer: the name detached where it still resolves to the location, the tags
the table held as a clone released, and the row ended.

## A table's grants are written before the table

A table's grants are written before the table: create and declare write them (owner, `parent` and `child`, under the
uuid the door minted) once the table's row holds the location under that uuid and before the backend records the table
(`object_grants.GrantsBeforeWrite`, the `before_register` of `tables.creation.declare_table`); register writes them
once its row holds the location and before its native register (`object_grants.seed_before_write`), a clone's `source`
edges before them, in the transaction that writes the row (`registering.claim_the_location`), and the edges of the locks
on its files between the two (`registering.lay_its_locks`). Every refusal and
failed write takes them back (`object_grants.take_back_seed`), unless a table stands under the uuid.

A door killed between its grants and its backend write leaves grants alone, which the drift repair revokes where it is
switched on: the ghost door keeps a table's grants while its row stands, from the door that makes the table until its
end, its time in the trash included (`grant_reconcile.judging`); a create or register that stopped owing its step is
undone by the catalog's timer, its grants revoked with its row.

A registration that stops after its row is written owes `register` on it, which the timer settles. Pinned by
`tests/integration/test_a_table_is_granted_before_it_is_written.py`, and on a real OpenFGA by
`services/catalog/tests/test_a_rename_into_another_namespace_needs_grant_authority_and_moves_the_parent_edge_whole.py`.

## How the timer settles a create or register

A create or register whose request stopped owing its step is settled by the timer (`catalog.api.name_steps`), which
first takes the step over in one conditional write (`table_rows.take_over`: its own token, a lease of its own) so
neither the request nor another replica's tick acts on the row while it judges. A create that holds a version is
completed wherever its name resolves to the row's location, whatever became of its namespace, since undoing it deletes
its rows; a store that does not say whether one stands leaves the step for the next tick.

A create that holds none, and a register once its admission was recorded, are completed where the name resolves in a
namespace that stands, unless the `parent` edge names another one (a missing edge shows nothing), and left for the
next tick while something above is being dropped. Every other one is undone (the name dropped or detached where it
resolves, a create's `.lance-reserved` marker and base record deleted, a register's record kept and a clone's tags
released, the table's grants revoked, the row and its data directories ended).

A create whose failed first write withdrew it (`table_rows.withdraw`, refused by `take_declared`) is undone even where
its name resolves. A step the timer cannot settle is logged, counted (`catalog.name_steps.failed`) and left for its
next tick; a settled one counts `catalog.name_steps.settled`. Pinned by
`tests/integration/test_concurrent_renames_leave_one_id_per_location.py` (with a drop, a recoverable drop and a
deregister racing a rename, the rival landed after the door read the row and as it acts) and
`services/catalog/tests/test_a_location_is_held_by_one_table_and_none_beneath_it.py`.

## A rename moves a pointer, never bytes

`rename_table` is backed in-process and answers 200. It moves a pointer, never bytes: `tables.rename.rename_table`
retires the source pointer and re-registers the destination at the source's own location, so version history, row
count and the directory all survive untouched — every V2 reader finds a table through its row's `location`
(`lance_docs/ns_catalog/namespace/supported-catalogs/lance-dir.md:55`).

## The rename's step on the row

The table's row is the door's race arbitration (ADR 0230 §1), not the call order: the `dir` backend arbitrates only
object-id ADDs, so a register at an occupied location commits and two deregisters of one id both succeed (measured on
pylance 12.0.0: eight barrier-threaded renames left eight live ids on one dataset, where `drop_table` on any destroys
the others' bytes). A table's row in `sjobod.governed_objects` holds its location (`claimed_path`, the decoded path,
under a unique index; `lakehouse.records.table_rows.TableRow`), and every change of the table's name is a STEP OWED ON
THAT ROW (`owed_step`, `owed_by`).

The rename marks `rename` before either backend call (`catalog.services.table_claims.mark`), which lands only on the
row at the revision the door's resolution read with nothing else owed, so of N concurrent renames of one source
exactly one marks and the rest answer 409 code 14 before touching the backend; the mark records the destination, the
location and where the table inherits from (`tables.rename.RenameDetail`).

A rename holds no transaction across a store call: it makes its two `__manifest` calls, then clears its step in a
second statement (`table_claims.settle`, the row held under the destination's name from then on), and a failed retire
or destination register puts the source back and withdraws the step (`table_claims.put_back`; `leave_to_the_catalog`
where a call may have landed).

## While a step is owed, nothing else acts on the table

While the step is owed nothing else acts on the table: every other mark, a drop's included, refuses 409 code 14, and a
registration of another name at the location is refused 400 code 13 (`table_bases.occupied_location_refusal`) and one
of the same name 409 code 14, so a RegisterTable of the destination landed inside the rename cannot attach a second id
to the renamed table's bytes. Two renames into ONE destination are arbitrated by `register_table` itself: the loser
answers the name's conflict (409 code 5) with its source put back.

A table whose row owes `register` and does not record `ADMITTED` (`TableRow.admitted`) takes nothing but its own registration:
its undoing leaves the files without the locks of its name. `DoorTable` refuses to be built for one
(`ResolvedTable.require_admitted`, 409 code 14), so every door that opens, reads, describes, commits to or vends for a table
does, and `locks._spot` refuses a lock placed on it. A door that takes `ResolvedTableDep` instead passes, so it must touch no
file. An admitted table never goes back, so the row as the request resolved it is enough and costs no further read.

A table whose row owes a `rename` into another namespace (`TableRow.moving`: the rename's detail names what it `entered`) can be
read and takes no rows, since an undo takes it back out from under the destination's locks. `DoorTable.require_staying`
refuses, 409 code 14, in `DoorTable.file_pending_commit`, which every commit passes, `version/create` included; in
`refs.create_branch`; and where a credential that writes is asked for (`credentials?tier=write`, and `vend_on_spec_door`, which
leaves out one nobody asked for). This state can begin after a request read the row, but the mark moves the row's revision and an
undo does not move it back, so the revision that a commit asks for anyway refuses a request resolved before it. A new door that
commits files its pending commit there; one that writes files without a commit asks `require_staying` itself, before its last
`require_held`.

The same holds for a clone while a table it reads, at any distance, is moving. Resolving a name reads in the row's own statement
whether the table's base record names another (`source_edges.table_at`, `ResolvedTable.reads_another`), so a table that reads none
pays nothing. For a clone `require_staying` runs one statement (`source_edges.reads_a_moving_table`), and its message names no
table, since the caller may not see it. The move marks the source's row and not the clone's, so the transaction that undoes it
moves the revision of every clone (`table_rows.settle` without a name, and `table_rows.end`): a request authorized under the
destination's locks is then refused by the revision.

## A stopped rename is settled by the timer

A request that stops between its mark and its settle leaves the step owed; once a request's lease has passed
(`catalog.services.request_lease.LEASE`, 15 min, judged on the database's clock) the catalog's `catalog-owed-steps`
timer settles it on what `__manifest` shows (`catalog.api.name_steps`): finished where the destination resolves to the
row's location, withdrawn where the source does, and where neither does the destination is registered there (the
source again where another table took the destination), its parent and child edges moved or put back to match.

A table whose warehouse was deleted while it had neither name is ended as a deregister ends one, since that delete
listed it nowhere. A rename whose own settle finds the step gone answers 409 code 14: the catalog settled it.

## A rename stays in its warehouse

A rename keeps its table in its warehouse: a destination naming another warehouse, or no namespace of one, is refused
400 before any right is asked (`request_reads.require_rename_within_its_warehouse`, on the shape rung), since a rename
moves a pointer in one directory catalog and never bytes, so no rename crosses tenants.

## A rename into another namespace moves grants

A rename into another namespace takes the table's grants along, so it asks grant authority: `can_move_under_same_locks` on
the table (`manage_grants and can_drop`) in `can_drop`'s place (`rungs.rename_relation`, asked by the router) and
`can_accept_moved_table` on the namespace it enters in `can_create_table`'s (`rungs.rename_landing_rung`), so under
managed access a writer brings no table in and an owner inside takes none out; a rename that keeps its namespace asks
`can_drop` on the table and `can_rename_within` on that namespace (a create's rung without its locks: no row moves).

## A move is judged by the locks it crosses

Which locks a move crosses only the recorded places tell (`sjobod.lock_places`), so `locks.require_judged` reads them in the
transaction that marks the rename, one statement, and raises `MoveCrossesLocksError` with the locks left behind and those
entered; nothing is marked then. The door asks `can_move` for the first and `can_accept_moved_table` again for the second
(`write_doors.require_past_locks`) and runs the rename once more with what it asked about as `judged`; a lock that is new by
then answers 409 code 14. A lock on the table itself goes with it, by its uuid, and so do the clones that read it, by their
`source` edge.

The mark holds the warehouse's row FOR SHARE and a place's step takes it FOR NO KEY UPDATE (`lock_steps.settle_place`,
`warehouses.keep_out_changes`), so one of the two sees the other: a mark refuses 409 where a place on the way is not
`locked`, and a place's step finds the rename owed across it (`lock_steps._moved_past`). It then deletes no edge, or writes
the edges and leaves the place `locking`, and answers 409; the timer takes the step again once the rename is settled. So
while the edge and the name of a table disagree, no place changes around it. Pinned by
`services/catalog/tests/test_a_project_locks_what_it_holds.py`.

## The edges of a renamed table

Where the table inherits from moves while the rename is owed on the table's row (`tables.rename.Reparent`, built by
`object_grants.parent_edge_mover`), so the name and the edge have one arbiter. Its `parent` edge moves in one OpenFGA
Write BEFORE the name; its `child` edge on the source is taken away with it and the one on the destination is written
only once the name is registered there, because a namespace's removal ends every object its `child` edges name
(`object_grants.end_removed_subtree`) and a table between its two names is in neither namespace's listing.

An undone rename returns the edge before its step is cleared, and so does a move whose answer OpenFGA lost; where
OpenFGA does not answer that either, the step stays owed and the catalog's timer returns the edge once it does
(`tables.rename._withdraw`, `name_steps._withdraw`). A refused move is no proof that the edge is right, since an
earlier unanswered one may have landed meanwhile: the request and the timer read the edge
(`object_grants.end_rename_at`), and while it names the namespace the table is not in the step stays owed for the next
tick.

A request returns no edge once the old name is gone, since the timer then finishes the rename. The arrival
(`object_grants._arrive_at_destination`) writes the `child` edge while the rename is still owed on the row, so no
rival rename, drop or cascade acts on the table between its registration and its edges being whole.

A `parent` edge already at the destination is an earlier attempt's and is finished by renaming there again, and so is
the move of a table found inheriting from the namespace it is named in and the one it enters both
(`_settle_an_unmoved_edge` takes the first away); one anywhere else refuses the rename 409 code 14 with nothing moved.

## A refused registration writes no tuple

A refused registration writes no tuple, and no door writes a second parent: a RegisterTable answered 409 changes no
grant, whatever its table lacks, and a create that keeps a table, or its owner's Overwrite, writes no tuple either, so
none puts the readers of the namespace a rename left, or died leaving, back on the table.

## The schema metadata door merges

`update_table_schema_metadata` MERGES — the spec text ("Replace schema metadata") is wrong about every backend. Probed
against a real `dir` backend: posting `{owner}` over `{owner, tier}` leaves `tier` standing. So omitting a key cannot
remove it, and the spec's request model types `metadata` as a strict `{str: str}` that cannot carry a null. A `null`
value deletes the key: no-null bodies stay on the native spec op, a body with any null routes to
`tables.schema.update_schema_metadata` (pylance's `update_schema_metadata`, the same dialect `update_field_metadata`
already speaks).

Never `replace=True` — the map a caller holds came from `tables.schema.user_schema_metadata`, which excludes
`lineage.*` and `sjobod.*`, so a replace silently destroys the table's self-describing coordinates.

## The platform's metadata keys

Those two namespaces are the platform's (`catalog/core/provenance_guard.py`): a set or a null of any `lineage.*` /
`sjobod.*` key is refused 400 at this door before the route split, in a create payload's schema metadata, in create
`properties` and in an `insert?mode=overwrite` payload (whose body then carries the table's own schema and field
metadata) and a `create?mode=Overwrite` over an existing table, which must keep each provenance column and key field
at its type and is written with the table's own fields and reserved metadata (`provenance_guard.keep_provenance`: the
Overwrite is a new version of the same table, its grants and history intact, recorded as `overwrite_table` with
lifecycle state `OVERWRITE` and announced on no control action, since no table came into being, committed by
`commit_stamped` and refused 409 code 14 when the table's schema changed since the request read it;
`insert?mode=overwrite` keeps the schema and so stays at the writer rung, ADR 0099); the platform writes them with
pylance directly, and a client creating from an upstream's schema strips its schema metadata first.

`description` is the one user-facing reserved key (the console renders it under the table name); everything else in
that map is opaque user data.

## The key's columns stay

`drop_columns` / `alter_columns` refuse to drop, rename or re-type the table's key: every field carrying
`lance-schema:unenforced-primary-key` plus its ancestors, by metadata, in any table. Measured on pylance 12.0.0, Lance
itself accepts all of those (a re-type strips the key); it refuses only `nullable=True` on the key (mapped to 400 in
`lance_refusals.column_op`) and changes to the key's field metadata.

## `register` judges the location first

`register` judges what it attaches: the location's spelling, its overlaps, reader flag 256 and the bases the dataset
declares (`catalog/services/table_bases.py`). The `dir` backend registers a location without opening it (measured on
pylance 12.0.0: a mixed table, an absent location and a nested path are all accepted) and keeps no location exclusive.

BEFORE anything is attached, `require_registrable_location` refuses an absolute location; one whose spelling is not
the place the store opens, by the base judge's own rule (`base_refs.names_a_location`, each segment percent-decoded
once: one that decodes to empty, `.` or `..`, holds a control character, a `?` or a `#`, or gains a `/` or `\` from
the decode, and a last one that ends with a space — pylance drops the tab from `x/.\t./<victim>` and opens the victim,
drops a `#` with what follows and a space at the end, and the store keeps a `?` under a re-encoded name; every judge
asks the same rule); a segment holding IAM policy syntax once decoded
(`vending.IAM_POLICY_SYNTAX`: `*` and `?`, which IAM reads as wildcards, and `${`, a policy variable, in every policy
a credential for the table is scoped by); a segment beginning with `_` once decoded; and one
overlapping a configured base. Any other `%` is a name: `describe_table` answers a registered
location's non-ASCII characters percent-encoded (`räksmörgås` -> `r%C3%A4ksm%C3%B6rg%C3%A5s`), so a rule refusing
every `%` would strand those tables.

A first segment spelled as a uuid is refused: the catalog lays out the tables it makes there. A location too long for
the policy of a write credential, the longest of a whole table's, is refused too, judged by building that policy
(`CredentialVendor.policy_characters`, from `table_bases.judge_before_registering`).

## `register` judges the dataset it attached

AFTER the register, its row already holding the location, `judge_registered_table` opens the dataset at the location
the backend RESOLVED: another registered table overlapping it, flag 256 (mixed data file versions, sticky; the message
names the recreate remedy) or a declared base nothing sanctions is a 400 `InvalidInput`; any other feature flag
pylance cannot open or maintenance refuses (`features.describe_gc_unsupported_flags`, inline deletions among them) is
a 406 (code 0); an open the store did not answer is a 503 and a dataset that is there and does not open a 500 (code
18, `catalog.core.store_refusal.store_refusal`); each deregisters what the call attached. An absent location still
registers.

## Re-registering

Never gate this on `unsupported_features()`: a table created with one external blob prefix in `initial_bases` sets
flag 16 and would be refused. The catalog's own re-registers (table and namespace undrop) log
`restored_mixed_file_versions` instead of refusing, so a governed table is never stranded in the trash.

A re-register that lands on the 409 path writes no tuple; it converges the table's base record (rows of the catalog's
database, `sjobod.base_records` and its `sjobod.base_entries`, keyed by the location's decoded path so a deregister
keeps it for the bytes; a claim's create, add or re-pin is one transaction, and a failed write releases exactly what
its claim changed, `lakehouse.records.base_registry`), never for a flag-256 dataset or one declaring a base nothing
sanctions, and a refusal whose detach fails is a 503 `PartiallyAppliedError` naming `attached: true`.

A registration at a location a table's row holds, whatever step that row owes, answers the occupied-location 400 code
13, before any clone-ending check. Only `main` is judged. Pinned by
`services/catalog/tests/test_a_register_refuses_a_table_that_mixes_file_versions.py` (flag 256) and
`tests/integration/test_a_planted_base_is_refused_and_freezes_nothing.py` (spelling, overlaps and bases).

## Registering bytes written elsewhere

`register_table` is the door for bytes written outside the catalog's own doors. It turns written bytes into a `table:`
object, seeds its `parent` edge and, for a person who holds both rights it asks without a time limit, `owner` (it asks `can_register_table` on the parent, the modifier's, above a create's
`can_create_table`, and then on the warehouse, whose `registrar` or modifier holds it, because the files may lie
anywhere in its bucket: `rungs.register_warehouse_rung`, `Write.also`), and every governed path (protection, trash,
credential vending, the FGA doors) keys off that object. It needs no warehouse, so it works in the reserved bucket.
