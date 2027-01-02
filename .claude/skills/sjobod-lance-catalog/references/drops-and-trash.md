# Dropping, the trash, protection and cascades

Tables and namespaces. Deleting a warehouse is `warehouses.md`; a deleted branch is `flags-branches-tags-clones.md`.

## `force=true` overrides protection and nothing else

`force=true` overrides the `protected` flag and NOTHING else — the FGA gate runs first and identically with or without
it. Test both delete doors for force-without-authz.

## Protection covers every rung

Protection covers every rung. Warehouses and projects carry `protected` on their rows. A warehouse's is set and
cleared through `POST /management/v1/warehouses/{warehouse_id}/protection` on its project's `can_administer`, a denial
answered the missing warehouse's 404, and recorded beside `protected_by`; the create door applies a `protected` it
names and carries it forward when it names none
(`services/catalog/tests/test_a_warehouses_protection_is_set_and_cleared_by_its_project_admin.py`).

A project's is set and cleared through `POST /management/v1/projects/{project_id}/protection` on the project's own
`can_administer`, the gate its delete shares (`administered_project`), a denial answered the missing project's 404;
its reads answer `protected` and `protected_by`, and a re-POST of the create carries it forward
(`services/catalog/tests/test_a_project_is_protected_and_retired_by_its_admins.py`). Both registries apply one rule,
`catalog.services.registries.protection_values`: arming an armed row keeps its armer, and clearing removes both
fields.

## Protection of tables and namespaces

Tables/namespaces carry it as columns of their own row in the catalog's database (`sjobod.governed_objects`, keyed by
the uuid the catalog minted for the object: `protected` and `protected_by`;
`lakehouse.records.governed_objects.GovernedObjectRow`, revision 0011, `catalog.services.protections`, ADR 0230 §1)
gating drop/deregister/rename (table) and drop (namespace), and no write of rows: an overwrite, a delete and a merge
ask nothing of it (ADR 0221). It guards no history reclaim (ADR 0150): `version/delete`, `tags/delete`,
`branches/delete` and `maintenance/run` are governed by authorization alone, since deleting a tag or a branch is what
makes its versions reclaimable, and a version that must survive is tagged
(`tests/integration/test_protection_guards_deletion_not_history_reclaim.py`).

The row is deliberately NOT schema metadata, so unprotect is never reachable through the properties door, toggling
never creates a table version, and the guard answers even for a corrupted dataset. An object with no row is
unprotected (ADR 0230 §13). Each arm names its caller as the armer the read answers (a warehouse's and a project's row
keeps its first armer, `registries.protection_values`), and the arming or clearing commits with its announcement, owed
in the same transaction (ADR 0230 §7).

A cascade reads its whole subtree's protection in one query (`hierarchy.require_descendants_unprotected`), and an
object's ending deletes its row (`catalog.services.object_endings`). Set via
`POST /management/v1/table/{id}/protection` / `/management/v1/namespace/{id}/protection`, at `can_set_protection`,
which the model gives an owner or modifier (`OWNER_SUFFIX_RELATION`; the `GET` at the same path asks
`can_get_metadata`, as the search that answers `protected` does, so the trail never records a read as an arming:
`_READ_AT_A_SET_DOOR`).

## A cascade checks every descendant's protection

A destructive CASCADE removes its children itself, bottom-up, and none of them reaches a door of its own;
`drop_namespace` therefore enumerates `catalog.services.namespace_subtrees.collect_descendants` whenever
`behavior=cascade` (with FGA on or off) and protection-checks EVERY enumerated id before anything drops, refusing 409
and NAMING the protected descendant; `force` turns the subtree lock exactly as at the named rung.

A destroying cascade deletes each removed object's row with the rest of what it holds; a recoverable one's mark keeps
each protection it overrode under `force`, so an undrop restores the subtree as protected as it was (each row is keyed
by its object's uuid, which no later object holds).

## A recoverable drop is a mark

Recoverable drops are opt-in. With `LANCE_TRASH_GRACE_DAYS` > 0 (default 0/OFF, because a grace period changes what
`drop_table` means for every caller) a drop marks the table's row in `sjobod.governed_objects` dropped and DEREGISTERS
it: the mark is the drop (ADR 0230 §1). One statement marks the row where it is not dropped already, no protection
guards it and no other request fences it (`catalog.services.trashing.mark_dropped`), in the transaction that owes the
drop's event, and owes the detach on the row (`owed_step`, `owed_by`, `owed_since`); the detach follows, then a
confirm (`trashing.confirm_drops`).

## A drop is completed, never undone

A drop is completed, never undone: a request that fails after its mark hands its step to the catalog at once
(`trashing.leave_to_the_catalog`), and a step a stopped request left owed is settled by the catalog's timer
`catalog-owed-steps` (`catalog.api.owed_steps.tick`, every 30 s) once it is older than the lease (15 min): a drop's
detach is completed, an undrop finished where the object resolves to its uuid again and the door's own question admits
it there, left owed where nobody answers the question, and withdrawn, the object detached again, everywhere else, a
release withdrawn.

A request detaches by name only while it holds its step (`trashing.step_held_for`, `retirement.STEP_HELD`, the lease
less a minute): past that it answers 409 code 14 and the catalog completes the drop, since the name may name another
object by then. The tick ends the row of a destroyed table whose location holds only a declaration's marker (a drop
that could not empty it hands it over, `retirement.destroy_held`), and leaves an emptied one for the purge.

A namespace's drop waits while everything standing in it is owed a drop of its own, and is withdrawn, announced as
`namespace_undropped`, where an object no drop marked stands in it; what that cascade had detached stays in the trash,
each restored by its own undrop. A step that cannot settle moves behind the others (`trashing.keep_owed`). A drop that
would detach a table without a uuid from beneath a lock stays owed until the lock is lifted, counts as no failure, and the
trash listing answers why in `waiting` (`trashing.keep_owed_until_unlocked`, ADR 0245). A
namespace's undrop restores the rows of its own cascade, by root and drop id (`trash.of_cascade`), never an earlier
cascade's leftovers under the same root.

Arming protection on an object a drop has marked answers 409 code 14 (`protections.arm`, one statement). Pinned by
`services/catalog/tests/test_a_recoverable_drop_and_its_undrop.py` and
`services/catalog/tests/test_a_door_that_stopped_after_its_change_is_announced_by_the_relay.py`.

## Undrop, tasks and purge

`POST /management/v1/table/{id}/undrop` re-registers from the row; `GET /management/v1/table/{id}/tasks` shows the
pending deadline (§2.4 per-object task visibility), beside the table's last maintenance pass
(`sjobod.maintenance_outcomes`). `purge=true` is the explicit opt-out — a caller who means "destroy the bytes, no
undrop" says so, and maintenance's task deletes them. A recoverable drop does not revoke the table's FGA tuples: its
undrop asks `can_drop` on them, so a revoke would put the undrop out of every caller's reach. So the grant listings
show them marked `trashed`, and `access/revoke` reaches a trashed object by the name nothing stands under
(`Resolver.dropped_to_revoke_on`), the declaring identity's whatever stands.

## The grace period is per warehouse

The grace period is per warehouse: `POST /management/v1/warehouses`' `delete_profile` (`{"mode": "hard"}`,
`{"mode": "soft", "grace_days": n}`, or `{"mode": "estate"}` to clear it; kept as `delete_mode`/`trash_grace_days` on
the record, carried forward by a re-POST naming none) decides a drop of any name in it (its first segment), else
`LANCE_TRASH_GRACE_DAYS`, which the estate's own warehouse always takes (`warehouses.grace_days_under`, read at the
drop and stamped on the row as its deadline). A warehouse answers the outcome as `effective_delete_profile`, by the
same rule. Pinned by `tests/integration/test_a_drop_is_kept_as_its_warehouse_says_until_its_deadline_releases_it.py`.

## The deadline ends the recovery

The deadline ends the recovery (ADR 0146): past `expires_at` both undrops refuse 409, and maintenance asks the
catalog's release door for the object (`POST /management/v1/trash/{kind}/{uuid}/release`,
`maintenance.services.trash_release`, ungated by the drift report and by `trashPurge`), which revokes the object's
tuples, announces a `grant_revoked` per principal (origin `trash_expired`) and stamps the row `released_at`. An undrop
and a release each claim the row in one statement on the database's clock (`trashing.claim_undrop`,
`trashing.claim_release`), act, and confirm, so of the two racing at the deadline exactly one acts.

The trashed object's own task asks it, held by a schedule until the deadline (`maintenance.services.trash_task`,
queued by the drop's announcement), and every audit and scan asks it for any object its task has not released
(`trash.due_for_release`, least refused first); one whose object stands again (`purge.still_registered`) or whose
location lies under no root that step read keeps its grants. The bytes wait for the purge.

A recoverable drop answers `DropTableResponse.transaction_id` as `<table id>$<its uuid>`, and a recoverable cascade
`DropNamespaceResponse.transaction_id` with one such id per table it detached; DescribeTransaction answers one from
the row (`Queued` inside the window, `Running` past it), asked on the trashed table's own grants
(`Resolver.trashed_as_transaction`).

## A trashed object is keyed by its uuid

A trashed object's row is keyed by its uuid (ADR 0173 §9): the name is free the moment its object is dropped, so a
table or namespace created there is another uuid and nothing blocks the create. The undrop and tasks doors stay
addressed by name: `trash.named` finds every row dropped under it, `?uuid=` names one, and the router asks the door's
rung on each candidate (`decisions.require_trashed`), so a door acts only on, and lists only, what its caller holds a
grant on.

Several candidates answer the undrop 409 (code 19) listing each uuid and deadline; a live object of another uuid
holding the name answers 409 too. A caller who lost the name finds the drop on
`GET /management/v1/warehouses/{id}/trash`: the route asks `can_get_metadata` on the warehouse, its candidates are
`warehouses.trash_owned_by`'s, each is judged on its own uuid (`visible_pages.judged_rows`), `?namespace=` keeps what
was dropped beneath a name, and it pages on name then uuid (`trash_doors.ListingKey`); every trash door answers
`trash_doors.entry`, `expired` read by `TrashRecord.past_deadline`.

A trashed object's row is read as a `lakehouse.records.trash.TrashRecord` (`trash.record`) carrying the database's
clock it was read at (`read_at`), which `past_deadline` judges by, so the catalog's replicas and maintenance agree on
which side of a deadline a drop is; every change to a row is `catalog.services.trashing`'s. Pinned by
`services/catalog/tests/test_a_warehouses_trash_lists_what_its_caller_may_see.py`. The row keeps `namespace_uuid` (its
namespace's at the drop) and, when a cascade marked it, `cascade` (the dropped namespace's uuid). A new table's claim
never takes a location the trash keeps for its name's dropped table: the trashed table's row still holds it
(`LocationHeldError`).

The purge judges a table record live by its location and a namespace record by its uuid, never by its name, so it
reclaims a trashed table while a table created since under the name stands. Pinned by
`services/catalog/tests/test_an_undrop_restores_the_trashed_table_its_caller_names.py` and
`tests/integration/test_maintenance_finds_a_table_under_the_spelling_the_catalog_records.py`.

## An undrop registers a relative location

`undrop` re-registers with a RELATIVE location: `register_table` refuses the absolute URI `describe_table` had just
reported and keeps a relative one as the literal key it is given, so the undrop passes the key the recorded URL
decodes to under the connection's root (`catalog.core.table_objects.relative_location`), where a registered
`räksmörgås`'s bytes are.

## A recoverable cascade

The CASCADE is recoverable too: with a grace period, `drop_namespace(cascade)` never issues the destructive native
call — a trashed row pointing at bytes that call deleted would be a lie — and instead marks every object of the
subtree in one transaction (one `kind`-tagged row each, one shared deadline, a descendant protected or dropped since
the door's check refusing it with nothing changed), then DETACHES the subtree (every table deregistered, namespaces
emptied deepest-first then dropped; tuples kept, the same rule) and confirms (`namespace_subtrees`).

`POST /management/v1/namespace/{id}/undrop` is the PLURAL undrop: it restores the rows one cascade marked
(`trash.of_cascade`: `cascade` equal to the chosen namespace's uuid), each claimed for the undrop, rebuilding every
namespace shallowest-first and re-registering every table (relative-location form), resumable (an object already there
is recovered under the uuid it was dropped with, and refused 409 under another). An undrop of either kind whose parent
namespace does not exist is refused 404 (code 1) and gives its claim back, so the parent can be undropped at once;
`GET /management/v1/namespace/{id}/tasks` shows the subtree's deadline; `purge=true` is the same explicit opt-out.

A RESTRICT drop and an Overwrite are not recorded; while the trash holds an unreleased object dropped from the namespace
(`trashing.dropped_from`; a residue row is none), each, and a destroying cascade, is refused 409 `HeldInTrashError`
(`holds` naming them) whatever the caller holds, and so is the release of a trashed namespace: a lock reaches the
trashed table and its clones over the namespace's relations. The repair of the locks puts a namespace that ended
earlier back into the trash (`api/ended_namespaces.py`). Declared-only tables (no recorded location) are skipped by undrop with a
warning: no bytes were lost.

## What maintenance may delete of a trashed table

A table's pass never touches a trashed table (`table_pass.run_table_pass` ends on `trash.keeps`, and the expiry reads
it again once it holds the table's history fence, `expiry._dropped_since`; the drop door takes no fence, so a drop
after that read is followed by one cleanup under the table's own policy); within maintenance the daily scan's purge
deletes the bytes of a drop past its deadline, opt-in (`trashPurge`, off in the chart) and gated on that scan's own
drift report (`purge.report_is_clean`), and `trashPurgeDryRun` reports what it would purge (`would_purge`); a
destroying drop's bytes (a residue row) are deleted by that table's own trash task, under neither gate. Time-travel
does not replace it: it does not survive `drop_table`.

## The trash doors maintenance asks

The trash is the catalog's to end, and maintenance deletes only a due record's bytes (ADR 0197). Maintenance's own
canned policy writes nothing (`lance.objectStorePolicy.maintenance`, `chart/templates/_helpers.tpl`): its due list,
cadence stamps and committed-file rows are the catalog's database's, so it asks four doors under
`/management/v1/trash/{kind}/{uuid}` (`api/v1/endpoints/trash_reclaim.py`, judgement `services/trash_reclaim.py`,
client `maintenance.services.credentials`), each asking `can_reclaim_trash` on the estate root, which only the
`reclaimer` estate role opens (granted to maintenance's ServiceAccount by the catalog's declaration,
`lance.fgaEstateRoles`):

- `POST .../release` revokes the object's grants once the record is past its deadline on the database's clock,
  claiming a row for the release (`trashing.claim_release`, which marks a table `REVOKING`), announces a catalog-signed
  `grant_revoked` per person and stamps the row (`trashing.confirm_release`, which takes the mark away). A release that is given
  up keeps the mark: no undrop restores the table (409 code 19), and no lock or gate comes into the project until a release ends;
- `POST .../credentials` vends a released table record's bytes session (`vending.ReclaimScope`: list and delete over
  its location in both spellings and its data directories and nothing else, a whole-bucket place refused,
  and none while a registered clone's tag stands on the table, `trash_reclaim.clone_refusal`, ADR 0198 §1);
- `DELETE ...` ends a released object once its place holds nothing (`catalog.services.object_endings.end_trashed`: its
  policy and contract, the records it holds under its uuid, its base record and with it a clone's tags, then its row,
  which holds its location and data directories, and with it a table's history holds), and owes the bus the purge's
  event in that transaction: maintenance's purge or its tombstone sweep signs it and sends it in the request's body,
  which is refused 400 without one;
- `POST .../refusals` counts maintenance's own refusals on the row.

A door refuses while another request's step on the object is owed. The release comes first, so the telling of each
person who loses access precedes any delete; maintenance's purge selects released rows only (`trash.due_for_purge`,
least refused first, as the database orders them), and the daily scan releases before it purges (`audit.run_scan`), so
a record the scan releases is purged and ended in the same run.

The catalog judges on reads no session writes: the path's kind and uuid, the row it marked, and the row holding the
record's location, which must be that uuid's (`trash_reclaim.place_holder`); a refusal is 409 code 19 and counted on
the row (`trashing.note_refusal`: `refusals`, `refused_at`, `refusal`).

## No table drop deletes bytes in the request

A destroying drop's door marks the table's row dropped as residue (`residue`, grace 0) in the statement that judges
its protection, with the drop's event owed, right before its `__manifest` row goes (`destroy_table`'s
`before_removal`). No table drop deletes bytes in the request: where the location holds a dataset, or files a failed
create left at a place the catalog laid out (`table_layout.are_the_tables_own`; a registered place holding no
`_versions/` is refused, here and by the purge), the door deletes nothing, confirms its step and answers
`DropTableResponse.transaction_id` (`<table id>$<its uuid>`, `Running` at DescribeTransaction), leaving the row (which
keeps holding the location), the base record, the policy and the table's grants; undrop refuses it (409).

Maintenance's trash task of the table (queued by the drop's announcement, by the hourly audit for a cascade's tables)
asks the release door, which revokes the grants and tells each person (`grant_revoked`), then deletes the bytes and
data directories under a reclaim session and asks the end door, whatever `trashPurge` says
(`maintenance.services.purge.purge_record`); a refusal reschedules it with a doubling wait. A clone's tags on its
sources are released in the request (`clone_endings.release_the_tags`), else its ending stays for maintenance's
clone-ending finish (`clone_endings.finish`).

A location holding only a declaration's marker is emptied in the request and the row ended there
(`retirement.end_destroyed`), with no `transaction_id` and its grants revoked by the door.

The purge deletes `_versions/` last. The control prefixes a drop, the purge and discovery refuse are one set,
`lakehouse.lancekit.reserved_segments`.

## A cascade removes each table as its own door does

A cascade removes each table as that door does: the namespace door's destroying and recoverable cascades and the
warehouse delete resolve each listed table's name again (`table_claims.still_listed`) and mark its row (the warehouse
delete owes `deregister`, a namespace cascade marks it dropped) before its `__manifest` row goes, so a rename landed
inside a table's removal answers 409 itself.

A listed table whose name names nothing by then left since the listing (a drop of its own or a deregister; a rename is refused
while the drop or the delete goes on): the cascade skips it and ends, announces and tracks only what it removed itself; one whose name another
table took answers the cascade 409. The destroying cascade and the warehouse delete resolve each name as its turn
comes; the recoverable cascade resolves every name before its first write (concurrently), so a table that changed
since answers it 409 at that table's turn.

## Every namespace drop raises a fence

The namespace a drop or an Overwrite names is checked after its own fence is raised, which refuses a rival drop. The
destroying cascade's descendant namespaces are dropped unchecked by name. Lance looks whether a namespace is empty and
then deletes its row, so a table recorded in between is left in no namespace (`lance-dir.md` § DropNamespace). So
every drop, plain or cascading, and an Overwrite raises a fence on the namespace's row
(`sjobod.governed_objects.cascade_fence`, `catalog.services.namespace_fences`) in a transaction committed before
anybody looks at what the namespace holds, and lowers it when it ends, refused or not.

The statement that raises it also judges the namespace's protection, and a protection is refused while the fence
stands (`protections.arm`). A second drop of a fenced namespace is refused 409 code 14, and so is a recoverable drop
of anything beneath it, or a recoverable cascade that reaches it (`namespace_fences.keep_out_drops`,
`trashing.mark_dropped`). The destroying cascade renews the fence after each table it destroys
(`namespace_fences.renew`), so a fence holds past the lease while its cascade works, and one a crashed pod stopped
renewing lapses one lease after its last renewal.

## What arrives under a fence is refused

A create, register, rename in, namespace create, table undrop or namespace undrop under a fenced namespace is refused
409 code 14, checked once the new object's row is written (a rename in: once its destination is registered, through
`rename_table`'s `admitted`, which records the rename `undoing` on the row's `owed_detail` before it puts the source
back, so the catalog's timer withdraws a rename whose undo failed and never finishes it under the fenced name,
`name_steps._undo`; a table's undrop: once it registered the table; a namespace's undrop: once it rebuilt its
namespaces and registered every table beneath, before it tells any; either undrop asks there too that its namespace is
the one it was judged on (`object_grants.require_undrop_admitted`), and, refused or unanswered, detaches or drops
again what it restored and gives it back to the trash, leaving its claim on what it could not take back for the
catalog's timer), so a create the drop did not see refuses and undoes itself (`object_grants.require_no_drop_above`,
which refuses a create in a warehouse being deleted too, a door from the delete's start until it finishes, the
catalog's timer only while an attempt runs it, since a delete that failed half way keeps its mark and may not finish
before the timer settled the table; pinned by
`test_a_rename_into_another_namespace_needs_grant_authority_and_moves_the_parent_edge_whole.py::test_a_cascade_fences_its_namespace_before_it_lists_and_a_refused_cascade_lowers_its_fence`
and `::test_what_arrives_while_an_empty_namespace_is_dropped_is_refused_and_leaves_nothing`).

A rename that starts beneath a fenced namespace is refused 409 code 14 before it moves anything: undone, it would have to
register its old name in a namespace that may be gone. `table_claims.mark` looks for the fence in the transaction that
marks the rename (`above`, through `namespace_fences.keep_out_drops`), and `raise_fence` in turn refuses while a table
beneath the namespace owes a rename (`table_rows.renaming_beneath`), since that table may have neither of its names in the
index and a drop would miss it. Pinned by the same file's
`::test_a_namespace_is_not_dropped_while_a_table_in_it_is_between_its_names` and
`::test_a_cascade_removes_each_listed_table_under_its_fence_and_none_that_left`.

A warehouse's delete raises no fence, and its mark on the warehouse's row works the same way with a rename: the
transaction that marks the rename holds that row and refuses one that is being deleted
(`namespace_fences.keep_out_a_warehouse_delete`), and the delete's own mark waits for it and is not set while a table in
the warehouse owes a rename younger than the lease (`warehouse_delete._start_delete`). What the warehouse holds is
listed again after the mark, so a rename that finished before it is seen under its new name. An older one is a stopped
request's: `warehouse_removal.lost_tables` finds its table and the delete ends it. Pinned by
`tests/integration/test_a_warehouse_cascade_revokes_a_grant_only_once_its_object_is_gone.py::test_a_warehouse_is_not_deleted_while_a_table_in_it_is_between_its_names`,
`::test_a_warehouse_delete_removes_what_got_its_name_just_before_the_delete_took_hold`,
`::test_a_table_left_without_a_name_ends_with_its_warehouse` and
`::test_a_warehouse_delete_refuses_every_rename_beneath_it_and_ends_each_table_it_listed`.

## A refusal part-way through a cascade

A refusal part-way through a cascade leaves the tables and namespaces already removed as the walk listed them (each
table under its own mark), and its filing is judged by the relay of events owed from what the store shows: each table
it removed is announced, and so is the root's drop, under this door, though another request dropped the root
(`NamespaceResolves` holds once the name names another namespace).

## Destructive decisions read strictly

Anything making a DESTRUCTIVE decision reads strictly, and only enumeration reads tolerantly. The trash is rows of the
catalog's database, shaped by its columns and checks (revision 0012), so no trashed object is unreadable, and a read
the database does not answer raises (503 code 17) and decides nothing.

Every such refusal tells an outage from a record (`catalog.core.store_refusal.store_refusal`): a store that did not
answer is 503 code 17, which a retry may clear; a record that is there and cannot be read as one is 500 code 18, which
only writing it again clears.
