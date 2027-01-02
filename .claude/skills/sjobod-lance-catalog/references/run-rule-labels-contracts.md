# The run rule, labels, data contracts and provenance

What governs a write besides its grant. How the commit itself is made is `commits-and-announcements.md`.

## The run rule

A table is under the run rule when any namespace on its path declares `sjobod.requires_run = "true"` (ADR 0156 C8, ADR
0211). The platform has no tiers and reads no layering vocabulary; `catalog/core/write_judge.py` holds the rule:

## Declared once, inherited

Declared once, inherited. Only the namespace's project admin (`can_administer` on `project:<p>`, the project of the
name's warehouse, `warehouses.project_of`) declares it, or the estate admin (`can_declare_unowned_run_rule` on the
root) where no project owns the namespace. It is declared at create, on `POST /v1/namespace/{id}/create`, and binds
every namespace beneath, whatever it declares itself (`write_judge.requires_run` walks the path shallowest first). The
catalog's own Overwrite is the only way to drop it, and it asks the same admin; no Lance operation alters a
namespace's properties.

What a declaration may say. `sjobod.requires_run` takes only `"true"`; `sjobod.tier` and any other `sjobod.*` /
`lineage.*` namespace key are refused 400 (`write_judge.declares_requires_run`).

## Every write is judged

Every write is judged. `route_guard.authorize` hands each non-read `table` / `materialized_view` door and each create
of one to `write_judge.judge`, with FGA on or off. The judge asks the route's declared rung first, then whether the
warehouse is active (`admits`), then, for a write that adds data to its namespace, reads the rule off the request's
`Resolver.namespace_properties`, the one description of each namespace the router, the judge and an event's namespace
uuid share, and audits `write_judge` with `requires_run`, whether the write had to name a run (`false` for a write
that adds no data).

What still reads `__manifest` in a commit, measured on pylance 14.0.3 (3 store requests a lookup): the resolution, the
walk's namespaces (each namespace inside the warehouse; the warehouse's own row is never read, since no door can give
it the rule), the guard before a native call (`require_named`) and the backend's own lookup inside that call: 4
lookups for an insert in `<warehouse>$<namespace>`; a stock append makes 1 (describe), 3 (`version/list`: resolution,
the backend's, the guard after it) and 4 (`version/create`), pinned by
`test_an_insert_a_create_and_a_stock_commit_read_the_namespace_manifest_only_for_their_resolutions_and_guards`.

Pinned by tests. `services/catalog/tests/test_an_undeclared_door_is_refused.py` walks every mounted route and fails
on a write that skips the judge;
`tests/integration/test_the_run_rule_is_declared_by_its_admin_and_judged_on_every_write.py` covers the admin gate
and the judged rule over HTTP.

## Under the rule a write names its run

Under the rule a write names its run (ADR 0156 C2). A write adding data to a table under the rule names its run and
inputs, and every named input, under the rule or not, must resolve to a table the committer may read
(`can_read_data`), or the commit is refused 400 code 13 with one sentence for an absent name and an unreadable table
(`write_doors.require_declared_inputs`, ADR 0183 §2); the catalog declares each input's uuid for the writing table's
uuid as rows of `sjobod.provenance_declared` immediately before each pending commit entry it files
(`DoorTable.declares`, `file_pending_commit`; a create through its `before_commit` hook), one row a pair of tables,
`ON CONFLICT DO NOTHING`, a pair already linked skipped (503 code 17 when the database does not answer, nothing
committed).

A declared input is kept for good: nothing deletes a declaration, since no door, commit or reconcile pass can tell
every commit that failed from one that landed with its answer lost. The commit's own announcement writes its
`sjobod.provenance` row and confirms its `sjobod.provenance_links` in the transaction that owes its event
(`OwedPublisher.owe`; the commit reconcile's `reannounce` the same), the reconciler's only provenance write. A clone's
links are written by its admission before it is admitted (`table_bases.admit_registered_table`,
`provenance.link_clone_from_thread`).

## The provenance doors

Three doors answer from them, each asking `can_get_metadata` on the named table and judging every other table on its
uuid (left out, `complete` false; a table reached only through one is `via_hidden`):
`GET /management/v1/table/{id}/upstream`, `.../downstream` (`?depth=` 1 to 20, at most 500 tables) and
`.../provenance?version=&branch=` (without `version`, the last commit that changed rows or columns;
`catalog/api/v1/endpoints/table_lineage.py`). A fourth, `GET /management/v1/projects/{id}/commits`, pages a project's
own commits newest first by `recorded_at` (`provenance.project_commits`; a table's project is its name's warehouse's),
each judged on its table.

A table that has ended (no `sjobod.governed_objects` row, or one with `released_at`) has no grants left, so the three
doors also ask `can_administer` on the project recorded for it and `can_administer_estate` on the root, in the same batch
(`table_lineage._shown_by`), and show it with `standing` false where one holds. The recorded project counts only while a
project of that id and `created_at` has a row (`provenance.seen`), so one created again under a freed id shows nothing. It
is the first one recorded, never taken while the table owes a step: its warehouse can be deleted then and the id taken by
another project (`provenance._SEE`). Until it has ended a table is never judged this way, also one whose undrop is
already refused and whose release maintenance still owes. The commits door leaves an ended table out for everyone.

## How a write names its run

The run is `catalog.core.run_context`: on `create`, `insert` and `merge_insert` it comes from the spec Context headers
`x-sjobod-run-id` (a UUID), `x-sjobod-job-namespace`, `x-sjobod-job` (all three or none: the run is the commit's
OpenLineage `parent`, ADR 0191), `x-sjobod-inputs` (a JSON array of `{table: [segments], version, branch}`) and the
door stamps it as the transaction properties `sjobod.run_id` / `sjobod.job_namespace` / `sjobod.job` /
`sjobod.inputs`; at `version/create` the catalog reads the same properties from the staged manifest, which may carry
no other `sjobod.*` key but `sjobod.author`, and refuses a `sjobod.author` other than the caller (a property any
committer can write proves authorship only because of that refusal).

A compaction and a restore add no data, so they name no run. A rename commits nothing a run can reach, so moving a
table into a namespace under the rule from one that is not is refused, and so is `register` into one, which attaches
bytes no run produced through the catalog. `update`, `add_columns` and `register` stamp no run into a
commit, so the rule refuses `update` and `add_columns` 406; the inputs a request names at the three are judged like any other's. The judge answers allow or refuse. Nothing reads the rule from a name.

## Ordinary labels classify and authorize nothing

An ordinary label classifies and authorizes nothing (ADR 0211); one defined as a lock is the next section. A project's admin defines its labels
(`POST /management/v1/projects/{p}/labels/define`, `GET .../labels`, `POST .../labels/{name}/delete`, 409 code 3 while
any object carries one): a name, a scope (`namespace`, `table`), a kind (`marker`, `free_text`, `enumerated` with
`allowed_values`) whose scope and allowed values only grow and whose kind never changes. `define` with `renamed_from`
changes the name of the definition's row (`object_labels.rename`), so the objects keep it; the unique constraint
refuses a second label of the name, 409 code 2.

An object's owner or modifier attaches them at `can_label`
(`POST /management/v1/{table|namespace}/{id}/labels/{set,remove}`; `labels/describe` at `can_get_metadata`,
`attachments` saying who set each and when), and `GET .../labels/objects?label=` lists the project's labelled objects
the caller may see. Rows (revision 0018): `sjobod.label_definitions`, a child of its project's row, unique by
(project, name), and `sjobod.labels`, a child of the object's `sjobod.governed_objects` row and of its definition's
(`catalog.services.object_labels`, `catalog/api/v1/endpoints/labels.py`); a rename keeps them, and the object's end,
the definition's delete and the project's delete each delete them by cascade.

The listing is a keyset read of the project's own rows (`labels_listing`) through `visible_pages.judged_rows`. No door
reads an ordinary label to decide. Pinned by `tests/integration/test_a_project_defines_labels_its_owners_attach.py`.

## A lock is a label that takes rights away

A definition with `locked` is a lock (ADR 0245, revision 0053). `locked` is part of the key that `labels`, `lock_places` and
`lock_holders` name a definition by, so the database refuses to attach a lock as a label and to place a label that is none.
OpenFGA decides who passes, on the object `lock:<definition uuid>`; the rows say what it should hold.

- **Two steps.** `catalog.services.locks` writes the row in a state that owes a step (`locking`, `unlocking`, `adding`,
  `removing`), and `catalog.api.lock_steps` writes OpenFGA and settles the row, its event in the same transaction. The door
  answers after both. `catalog-owed-steps` takes a step older than 30 s and ends each clearance whose time is up; one it cannot
  settle moves behind the others (`locks.keep_owed`). A holder's step holds the project's row first and drops an `adding` row
  whose project is being deleted, whose tuple would count for a later project of that id.
- **A namespace's place is a name, its edge a uuid.** `settle_place` reads the trash, the store, and the trash again inside its
  transaction, since a drop marks before it detaches and an undrop attaches before it clears the mark. Before the store it also
  reads the creates of the name that are filed and unfinished (`events_owed.namespaces_being_made`). A missing bucket holds
  no standing namespace.
- **A namespace arrives locked.** `lock_steps.lay_on_arrival` writes the switch and the edges of the places at its name before
  the first relation that lets somebody in: in a create after its filing and before the grants
  (`object_grants.seed_namespace_before_write`), in the link repair before the `parent` edge. It costs one statement where no
  place is. Where one is, it holds the places `FOR SHARE` until the edges are written and refuses, 409, on one that is
  `unlocking`. A new way to make a namespace, or to link one, calls it at the same point.
- **A lift goes by what `GET` shows** (`locks.lift`), never by the store, so it reaches a lost bucket. `trashed`
  reaches every table of the name in the trash, and without it none, so a repeated request lifts nothing more.
- **An end is at most `LONGEST_CLEARANCE` off**, because OpenFGA refuses a longer duration.
- **The switch first.** A lock without its `everyone` tuple refuses nobody, so `switch_on` writes it with the definition, and
  each place writes it again with its edges.
- **Order.** Every change takes the project's advisory lock (`hold_project`), because a place and the removal of the last
  manager write different rows. A place holds the warehouse's row, and a warehouse's delete looks for places once it has marked it.
- **No other door.** The tuple door refuses the relations `lock`, `lock_manager` and `source` and every `lock:` object, but
  deletes a `lock` edge that no row accounts for (`lock_steps.delete_unplaced`, which judges it while it holds the project's
  locks and refuses, 409, where a place came meanwhile), and a `source` edge that no record accounts for
  (`source_edges.delete_unaccounted`). The latter holds both tables' rows, reads the records after them, and refuses where either
  table has ended (403) or the clone owes a step (409), since a registration writes its record under that step. Ids are compared
  as OpenFGA holds them, as text: an end that `minted_uuid` refuses was never a table of ours, so the repair keeps that edge
  with an alarm and the door deletes it, on an object spelled as it is stored.
- **What an uncleared owner loses.** A door that takes rows away for good asks a verb of its own beside the lifecycle's:
  `can_overwrite` (a create with `mode=Overwrite`, a staged `Overwrite`), `can_request_erasure`, and `can_discard_history` (a
  version, branch or tag deleted, `maintenance/run`, a table's or a namespace's policy). Drop, undrop, `branches/restore` and
  `maintenance/preview` keep `can_drop`. Nobody is given a locked table's files: `vending.md` § A locked table.
- **A named input hands its locks on.** `write_doors.require_declared_inputs` is the one place every write that names inputs
  passes, the staged commit too. Once each input may be read, `api/authz/locked_inputs.py` refuses, 403, unless the target is under
  every lock the input is under, or the writer holds `can_lift` on each it lacks (under a permit both subjects).
  `services/input_locks.py` reads that from the rows in one statement. Where there are clones among the tables, however many, it
  costs one more, one for each link of the longest chain, and one for all that they read. On the target only a
  place that is `locked` counts. `locked` is asked beside `can_read_data`, and a yes that no row accounts for refuses everybody. A new door that takes inputs passes them through the same function. It leaves the target it
  judged in `resolver.judged`, and the write lands in that table or in none, 409: `DoorTable` holds the other doors to uuid and
  revision, and a create of any mode passes `judged` to `table_claims.require_judged` and `take_declared`.
- **Alarms** (`catalog.api.lock_alarms`, `catalog.locks.alarms`): a relation changed past the doors, and `manager_appointed`, a
  lock manager whom a person appointed at the door. `settle_holder` raises that one, so the timer does
  too, and a row with `managed_by` git raises none. It and the `lock_change` audit record are made inside the step's transaction,
  right after the write to OpenFGA: a step that stops then tells twice, and never not at all. The repair, the clones' edges and the
  tuple door tell there too, of what OpenFGA answers that it wrote or deleted.
- **A gate is a lock without a label.** A project that names `expects_locks` has one (`sjobod.projects.gate`, `gate_shut`;
  `catalog.services.project_gates`), and `gate_steps.settle` brings OpenFGA to what the row says: its edge on every warehouse,
  and `everyone` while a lock is missing. The change door, the doors that settle a place or a holder, `catalog-owed-steps` and the
  repair all call it. `gate` with no name in `expects_locks` is a gate being taken away. A new warehouse gets its edge
  before its grants (`project_gates.laid_on`). It has no row in `lock_places`, so what reads those never sees it: it is not
  handed on, kept on files or lifted. A lock is missing until it lies on every name in its definition's `declared_places`, which git
  sends with the definition (`places`) and only the lock endpoints show; what may change that calls `locks.open_what_waited`. Code that reads `lock` edges asks `project_gates.is_a_gate` before it calls one unaccounted.
- **While a gate is shut no table ends.** A new way to end a table's row calls `project_gates.refuse_an_end` in the transaction
  that ends it, and one that ends what may hold tables calls `refuse_to_end_above`. One that asked before a transaction asks
  again in it, since the gate may shut in between. A timer keeps the step owed on
  `ProjectWaitsError`. What deletes relations before the row (`name_steps._end`, a release, a warehouse's delete of its trash)
  first calls `project_gates.begin_an_end`, which holds the project's locks, and records `REVOKING` in the same transaction.
  `expect` and `locks.place` refuse, 409, while such a row stands, whether or not it owes a step
  (`source_edges.refuse_while_one_ends`): a release or a delete that was given up keeps the mark until another finishes it.
- **A release** (`POST .../locks/{name}/release`, `locks.release`; `locks.release_declared` in the declaration's tick) clears
  `managed_by` and the definition's `declared_places`, and nothing else: a state that is owed stays owed, and `changed_by` goes on naming who asked for it. A manager
  still `adding` is not released, since `lock_steps.settle_holder` raises `manager_appointed` for one that is not git's.
- **The repair** (`catalog.api.lock_repair`) brings OpenFGA back to the rows, before a pod serves and every 5 minutes, also in
  a read-only window, and counts each difference in `catalog.locks.alarms`. It deletes on OpenFGA and the rows alone, keeps a
  `lock` edge without a row, and leaves a row that owes a step to that step. What it cannot read, it does not mend.
  A project that fails for a reason of its own keeps no other from being judged (`_Repair.apart`), and the tick fails at its end.
  Only OpenFGA or the database not answering stops a repair or a start; whatever else the store or its credential raises is an
  unread bucket. A start has one budget (`_START_SECONDS`, of which `_START_READS_SECONDS` for buckets, read side by side on
  threads of their own). What is not judged by then, for whatever reason, goes to one loop on every pod (`_until_judged`), every
  30 s, which logs each error once. The repair reads OpenFGA with `fga_reads.every_tuple`, which has no page limit, and what
  lies beneath a place only once the project's locks are free again. It lays no edge on a table that is released or being ended.
  It begins with the clones' edges (`source_edges.mend`). Its timer's tick first counts the steps nobody finished, with the
  projects where a lock could miss a clone (`catalog.locks.steps_owed`), and the projects where a lock lies and
  nobody manages it (`catalog.locks.unmanaged_projects`), and the projects whose gate is shut
  (`catalog.locks.waiting_projects`). Only the replica that ran the last window reports them.
- **A clone follows the locks of what it reads** over `source` edges, which `catalog.services.source_edges` derives from the base
  records. A registration writes them (`stand`) with its row and again with its base record, and every door or timer that deletes
  an ended table's relations does it through `ended_sources.revoke_relations`, which first leads each clone around that table
  (`source_edges.go_around`), one that owes its own deregister too, since that may fail and give the clone back. All
  of them hold one advisory lock while they judge and write, and ends share it while they look for such clones. A table that reads
  nothing and is in no record takes none: the transaction that writes a record first waits for the claims of the places it names
  (`table_rows.hold_off_claims`), so either it sees the table's row, or the table's registration sees the record. So `mend`, the
  repair's pass, finds nothing to write but for clones older than the edges, and tells of an edge it wrote only while a lock lies
  somewhere, as soon as OpenFGA has it. It mends 100 clones in a transaction. One whose row is held is left for a transaction of
  its own, and past the wait the others are mended all the same. It reads the edges of tables with a record alone, so the grant census
  finds a `source` edge on any other table (`source_edges.on_no_clone`, one snapshot for all of them), within the hour that
  maintenance's audit asks it. A registration and `locks.place` refuse (409, code 14) a chain of more than 8 clones or a ring;
  `clone_chain_too_long_for_locks` is a warning only where a project of the chain has a lock. `labels/describe` tells of these
  locks with `lies` `source` (`input_locks.on_sources`). Whatever `lies` says, it names a lock of another project than the
  object's only to a caller who may see the labels there (`decisions.shown_labels_of`). Pinned by
  `services/catalog/tests/test_a_clone_follows_the_locks_of_what_it_reads.py`.
- **The locks of a table that ends go to its clones** (`catalog.services.ended_sources`). `hand_on` writes a `locking` place on each
  clone that reads the table directly, for every lock on it or above it that is not being lifted. `end_table_row`, the
  only way a table's row is deleted, calls it before the delete, which takes the table's own places along, and
  `revoke_relations` where the row still stands, as after a release from the trash. `revoke_relations` then writes the edges of those
  places (`lay`) and only after them deletes the table's relations. The timer settles the rows, with no actor in the event. A clone
  being registered is found by the `reads` that its row's step carries (`source_edges.name_what_it_reads`), since it has no record
  yet. `locks.place` holds the table's row, so that no place is written on a table after its locks were handed on.
- **The locks of a table that ends stay on its files** (`catalog.services.locked_locations`). `remember` writes a place with a `location`, a
  path as `claimed_path` spells it and no edge, for every lock that holds on the table and is not being lifted: at its location and at
  each data directory. Those are the locks on or above the table and on or above each table it reads, along the whole chain
  (`source_edges.recorded_sources`; `locks.holding_on` is the one query for the locks on or above a set of tables, which `hand_on`
  asks too). The chain follows the base record and, until a registration is settled, the `reads` in `owed_detail`, so
  `table_rows.record` adds to that detail and never replaces it. `ended_sources.end_table_row` calls it after `hand_on`, where its caller says `files_stay`: false for a `create`
  that is undone, a destroyed table whose location is empty, and a table whose files the purge deleted.
  A registration undone before its row recorded `ADMITTED` keeps none: what covered the files still lies there.
  `remember_directories` does it for directories a table gives back, whose places its caller holds (`hold_within`).
  `registering.claim_the_location` calls `take_up` after the claim, so an ending of the last holder has committed and its places
  are seen: it raises `LocationLockedError` with the projects nobody asked about, the door asks `can_register_at_place` on each
  and claims again. `take_up` then writes `locking` places on the new table, and `registering.lay_its_locks` their edges after
  the commit and before any grant. The places on the files stay until `table_claims.settle` ends them with the step `register`,
  for the request and the timer alike, so an undone registration has nothing to put back. A place that is `unlocking` refuses,
  409. Hold these places (`locked_locations.hold`) before a path is claimed or a table's row is held. Places are held by id, all
  that a transaction changes at once (`locks.lift_all_of`).
- **A place lies where the table is, and belongs to its lock.** So a lock can lie in another project than its own, and what asks in
  which projects locks lie goes by the warehouses of the places (`source_edges.projects_with_a_lock`). A delete of a
  warehouse or a project where a lock lies asks `can_release_place` on it (`lock_release.released_by`; 409 code 3 without it). It lifts
  the locks from names and tables (`locks.lift_from_names`, `locks.lift_all_of`) and settles them itself, the project's before its
  grants go. Places on files stay: they name no warehouse that must exist, and after their project's delete no `definition` or
  `project`, so read `row.of` only where a lock is certain. Besides a lift
  and a registration, only a purge of the files ends them (`locked_locations.forget`, `kept_directories.end_all`).
  The repair keeps a `lock` edge on a table that
  has ended without an alarm (`lock_repair._ended_tables`): a request stopped before it deleted the table's relations.
- **Offboarding is never refused** for a lock: it marks the principal's rows before it revokes, and answers
  `projects_without_lock_manager`, every project of the estate where a lock lies and nobody manages it, on a repeat too.
- **A lock's delete tells its holders**: `lock_steps.tell_that_it_ends` owes a `grant_revoked` for each, before the rows go.

Pinned by `services/catalog/tests/test_a_project_locks_what_it_holds.py`.

## A table's data contract

A table's data contract is checked on every commit, and nowhere else (ADR 0212). A table's modifier sets an ODCS v3
document at `POST /management/v1/table/{id}/contract/set` (`can_set_contract`, `modifier_effective`;
`contract/describe` at `can_get_metadata`, `contract/delete` at `can_set_contract`;
`catalog/api/v1/endpoints/contracts.py`, `catalog/services/contracts.py`). The document is read strictly: a `quality`
rule, `slaProperties` or `unique` on a column that is no primary key is refused 406 (the catalog scans no data and
runs no timer), a field outside the enforced subset 400, a contract the table does not meet now (main or a branch) 409
code 19, and one that takes back what the standing contract promises without a higher major version 400.

`required` is a non-nullable Lance field, `primaryKey` a field of Lance's unenforced primary key, `physicalType` the
column's Arrow type as pyarrow spells it. The contract is a row of `sjobod.contracts` in the catalog's database, keyed
by the table's uuid, so a rename keeps it and the table's ending ends it (its foreign key's cascade).

A set is one transaction: it reads the row, writes over it only while it is still the version it read (of two sets at
once the second is answered 409 code 14), and reads the table again before it commits, so a refusal leaves the
contract as it was; a document holding a NUL is refused 400, since the database stores none. Set and delete announce
`table_contract_set` / `table_contract_deleted`.

## A commit is held to the contract

A commit that drops, renames, retypes or loosens a contracted column is refused 409 code 19 (`contracts.require_kept`,
which refuses only a violation the commit introduces over the version it follows, so a table already breaking its
contract is not frozen) where every commit passes: `managed_versions.judge` (a stock client),
`tables.commits.commit_stamped` (every catalog door, a restore and the create door's Overwrite included, the last
judged before its rows are written too). Each reads the contract where the commit is judged (`DoorTable.contract` from
a thread, `DoorTable.read_governance` on the loop; `catalog.services.table_governance`), never when its door resolves
the table, so a commit is answered 503 code 17 while the database does not answer and a door that commits nothing
reads no contract. Pinned by
`services/catalog/tests/test_a_stock_client_commits_every_operation_through_version_create.py`, two sets at once among
its cases.

## The user's pipeline writes and marks

Every table is written through the catalog, and the writer is the user's pipeline (ADR 0154, ADR 0155): a table is a
`table:` object with a record and ownership tuples from its first row, and the catalog announces every committed write
on lineage. Moving rows between tables runs on the user's own compute and orchestrator; the lakehouse runs no stage.
Marking a version ready is the pipeline's own tag (ADR 0212): the catalog serves no gate, publish or promotion.

A pipeline tags the version it vetted through the spec's tag doors (`tags/create`, `tags/update`, at `can_create_tag`
/ `can_update_tag`, which a modifier or a `tagger` holds), under any name; the tag doors refuse only `sjobod.clone.*`,
the tag a registered clone holds on its source, and `sjobod.trash.*`, the tag that keeps the version a deleted branch
was cut from (`tags._refuse_a_catalog_tag`). A governed row needs no column (C9): the platform names none.
