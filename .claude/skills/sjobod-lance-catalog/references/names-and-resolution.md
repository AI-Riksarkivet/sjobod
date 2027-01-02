# Names, uuids, and how a door resolves them

What a name may be, how it is routed to a warehouse, how one request resolves it to a uuid and a location, and what a
caller who sees nothing is told. A table's row itself is `table-rows.md`.

## What a name may be

Identifier: segments joined by the delimiter `$` — `["a","b","t"]` ↔ `a$b$t`. The root namespace is the delimiter
itself. `$` is the spec's (`spec.yaml:2314-2318`) and no setting changes it: the router's shape rung
(`request_reads.require_request_names`, between `authenticate` and `authorize`, so 400 before 403) refuses a
`?delimiter` other than `$`, and refuses every segment a naming door is handed (a create, declare, register, namespace
or view create path id, a rename's destination, a batch's ids) that is not a name: Unicode NFC, 1 to 255 characters,
no `$`, `+`, `/`, control, bidirectional control or invisible character, no edge whitespace
(`identifiers.require_new_name`, ADR 0173 §4).

## How the path is read

`*` and `?` are names, since no name reaches a vended policy. The catalog reads its path from `raw_path`
(`catalog.api.path_reading`): a bare `+` is a space, as pylance's Rust `RestNamespace` sends one, a `%2B` stays a `+`
(so refused), and a `%2F` is refused 400 before routing. The Gateway's `/api/catalog` route forwards the path
unrewritten and the catalog strips the prefix itself (`LANCE_PUBLIC_PATH_PREFIX`), since Traefik's URLRewrite rebuilds
the path from its decoded form.

## A name's first segment is its warehouse

A name's first segment is its warehouse (ADR 0206): `acme$bronze$t` is table `t` in namespace `bronze` of warehouse
`acme`. The catalog routes every `{id}` by that segment (`catalog.api.dependencies._route_for`, `get_namespace`,
`NamespaceRootDep`): the estate's own warehouse (`settings.estate_warehouse`, always `lance_catalog`) is served from
`settings.root` and has no row in `sjobod.warehouses`; any other is served from its row's bucket, `s3://<bucket>`,
read once per request (`dependencies.ServedWarehouse`, kept on `request.state`; a database that does not answer is 503
code 17, so through an outage every tenant's door answers it); a first segment naming no warehouse is served from no
catalog (`core.namespace.NO_WAREHOUSE`, every name absent), so nobody learns which warehouses exist.

A deactivated warehouse refuses every operation beneath it but an `access/revoke` 403, told only after the router's
permission check passed (`route_guard.authorize`, then `dependencies.require_active_warehouse`; `Resolver` resolves
its names without refusing), so a caller holding nothing on it is answered as for any other name. A timer's tick,
which holds a name and no request id, routes through `namespace_for_warehouse`.

## Ids of one and two segments

A one-segment namespace id is the warehouse itself, governed as `warehouse:<id>` (`dependencies.warehouse_object`):
only its read doors answer (`list`, `table/list`, `describe`, `exists`, `access/my-permissions`), and every other
namespace door is refused 400 naming `/management/v1/warehouses`; a table or view id needs three segments at least,
refused 400 otherwise (`request_reads._require_a_name_inside_a_warehouse`, on the shape rung, so 400 before 403).
`GET /v1/namespace/$/list` answers the warehouses the caller holds `can_get_metadata` on, the estate's included
(`warehouses.served_ids_after`), and `GET /v1/table` pages the table rows, a deactivated warehouse's among them.

A rename keeps its table in its warehouse (`request_reads.require_rename_within_its_warehouse`, 400): a rename moves a
pointer in one directory catalog and never bytes.

## Depth, and the warehouse's own row

`MAX_NAMESPACE_DEPTH` is 9 and counts the warehouse: the deepest namespace a door makes has 8 segments, the
warehouse's included. Each warehouse root's directory catalog holds a row named after the warehouse, carrying a minted
`sjobod.uuid` (`warehouses.ensure_catalog_row`), because the `dir` catalog refuses a namespace whose parent has no row
(measured on pylance 13.0.0: `create_namespace(["acme", "bronze"])` raises `NamespaceNotFoundError` "parent namespace
'acme'" until row `acme` exists): the warehouse door and the declaration converge write a tenant warehouse's, the
catalog's boot the estate's.

Names in each root's `__manifest` are therefore full ids (`acme$bronze$t`). Names are unique per warehouse, and two
warehouses may hold the same names. Pinned by `tests/integration/test_warehouse_routing.py`.

## A namespace is a row of `__manifest`

A namespace is a `__manifest` ROW, not a directory (the `dir` impl the chart runs — `LANCE_REST_IMPL=dir`). Only a
TABLE materialises a directory. Any scan that enumerates namespaces by listing directories silently returns `[]` on
every real estate — which reads as "checked and clean". The reconciler's `unreachable_namespaces` (a top-level row on
a root that does not serve the warehouse it names, so no name reaches it; reported, never gating the purge) reads each
root's `__manifest` rows for that reason.

## Every table and namespace has a uuid the catalog mints

Every table and namespace has a uuid the catalog mints (ADR 0173). A table's is its row's key in
`sjobod.governed_objects`: create, declare and register mint it and write the row (`table_claims.claim`; a declaration
writes its row before any backend call, and a failed one removes its marker and ends the row), a create into a table
an earlier request declared keeps that declaration's (`take_declared`), a rename keeps it and changes the name the row
holds, a recoverable drop and both undrops keep it, and a destroy or deregister ends the row, so a re-created name or
a re-registered location gets a new one.

A row nothing ended keeps its location from every new table, whatever its name: a stopped door's row owes its step,
which the timer settles and so frees or keeps the location. Revision 0015 of the schema deletes every table row it
finds (nothing is migrated, ADR 0230 §13), so a table made before it is unidentified until the estate admin
deregisters it or a cascade of its namespace or warehouse detaches it (`namespace_subtrees.detach_unidentified_table`,
after a recoverable cascade's mark, or by the timer that completes a marked drop, kept by no trash and announced as
`table_deregistered`; its bytes going only with the warehouse's `purge_bucket`).

A namespace's is its `sjobod.uuid` property in its `__manifest` row: both create doors and the provenance boot mint it
(`identifiers.with_minted_uuid`), an undrop restores it from its trashed row's `properties`, and an Overwrite mints a
new one. DescribeTable and DescribeNamespace answer each as `sjobod.uuid`, and every create, declare, register and
namespace door refuses a caller's `sjobod.*` property (only an admin's `sjobod.requires_run` on a namespace). Pinned
by `tests/integration/test_the_door_that_makes_a_table_or_namespace_mints_its_uuid.py`.

## Every record is keyed by the object's uuid

Every record kept for a table or namespace is keyed by its uuid (ADR 0173 §8): in the catalog's database its
protection and maintenance policy, which `catalog.services.object_endings` ends with the rest, and its data contract,
labels, maintenance's due row and its cadence stamps (`sjobod.maintenance_due`, `sjobod.cadence_stamps`), which its
row's delete deletes, a write of either racing that delete writing nothing
(`governed_objects.written_while_it_stands`); an erasure obligation and its release (each naming `uuid`/`table_uuid`);
a table's commit authors, filings, marks, committed files, history holds and commit turns, which its row's delete
deletes (a take after it fails the foreign key: `HistoryEndedError`, `CommitTurnBusyError`); the object store keeps
no record of an object.

A door resolves the uuid from the name it is addressed by as the request resolved it (`ResolvedTable.require_uuid`,
`objects.identify_namespace`; a deliberate fresh read is `objects.standing`) and refuses `InternalError` for an object
that records none, never reading it as unprotected. A rename moves no record and no grant (only, into another
namespace, its parent edge), and its row changes only the name it holds: the row and its data directories are keyed by
the uuid; a table created later under a dropped name holds a new uuid and inherits nothing, even where an ending was
lost.

Every door that ends an object (drop, deregister, a cascade, the trash purge) ends that list through
`catalog.services.object_endings`, under the uuids it read before the object went. The hold, due, erasure and
project-policy listings name each table as it is named now (`table_claims.names_now`: the name the row of the record's
uuid holds, while that row is not dropped and holds the record's location; one read of the database however many
records) and filter it under that name; a record whose table is gone names no table and is listed to no one, since the
name it kept may belong to a new table now.

A door resolves its table once and opens the location it resolved (`table_claims.DoorTable`), so a uuid and a location
never come from two resolutions. Pinned by `tests/integration/test_a_rename_carries_what_the_table_holds.py`.

## Every grant is held by the object's uuid

Every grant is held by the object's uuid (ADR 0173 §8): OpenFGA objects are `table:<uuid>` and `namespace:<uuid>`
(`fga_ids.table_object`, `fga_ids.namespace_object`), the parent and child edges join uuids, and a namespace directly
in a warehouse (a two-segment name) has `warehouse:<id>` as its parent. Every door stays addressed by name and
resolves it ONCE per request (`catalog.api.dependencies.Resolver`, `ResolverDep`, which `authorize`, the write judge
and `ResolvedTableDep` share), so a door acts on the table it authorized.

## What a renamed or new name inherits

A rename writes no tuple, except that a rename into another namespace moves the table's parent and child edges while
the rename is owed on the row (`object_grants.parent_edge_mover`); a table created again under a dropped name is
another uuid and inherits nothing; a name holding a space never reaches OpenFGA.

## Hidden and absent names answer alike

A refused rung on a table or namespace the request names, whatever the door asks (a read, a write, a create in its
parent, both names of a rename, a grant, a revoke), is told as a 404, and a `mode=Skip` namespace drop as a success,
alike for an absent and a hidden name, so the answer never depends on whether the name holds an object
(`decisions.refuse_as_absent`, called only by `require_rung` and `require_trashed`; the audit record stays a denial of
the relation asked, except that a skipped drop of a name that holds nothing refused nothing and records none): seeing
a namespace is not seeing its children, since the model grants `can_get_metadata` upward from any one child.

A caller who sees the object keeps the 403 naming the relation. A rung asked on an OpenFGA id (a clone's source, the
estate verb) and the batch doors keep their 403. It converts for a caller holding `can_get_metadata` on ANY ancestor
namespace that stands, a hidden one between them never ending the walk, or on an object a recoverable drop trashed at
the name or an ancestor's, whatever stands there now (a cascade leaves children whose parent went too). An outage of OpenFGA
meanwhile is a 503, for a hidden and an absent name alike. Without a permit a hidden name still costs one check more than an
absent one; under a permit both are asked the same.

The warehouse, a name's first segment, is one of the ancestors asked (`Resolver.object` answers a one-segment name as
`warehouse:<id>`), so a name directly in a warehouse is answered 404 to a reader of the warehouse; a caller holding
nothing on it is answered 403 for any name in it, and for a warehouse that does not exist, alike. Pinned by
`services/catalog/tests/test_an_absent_object_is_not_found_rather_than_forbidden.py` on a real OpenFGA.

## Every table door acts on the resolution

Every table door acts on the one resolution of its name: each door that reads or writes a table's data or metadata
takes `DoorTableDep` (`table_claims.DoorTable`), opens and commits at the location the resolution read, never at the
name, and each open refuses 409 code 14 (`TableChangedError`) unless the row holding the location is the one the
resolution read, at its revision, and not dropped (`DoorTable.require_held`, `require_held_as` on the door's own
transaction where it holds one): a drop, an undrop, a rename and a deregister each move the revision, and a table
created or registered at the location since holds another uuid. Where the resolution itself read a table marked dropped,
the refusal names the drop or undrop its row still owes, which the catalog's timer settles.

Every write Lance serves on a handle commits through one opened there, main's merge, restore and schema metadata
included.

## Native calls take a name, so the door asks around them

A native call takes the name and no location, so around it the door asks whether the name still resolves to the
location under that row (`require_named`): after a native read, its answer discarded and its failure told the change
first (`DoorTable.read_natively`), and right before a write Lance serves only through the namespace: both version
finalizes (`version/create`'s and `commit_stamped`'s, the backend's put-if-not-exists, `DoorTable.finalize_version`)
and backfill (`DoorTable.write_natively`).

## Describe and read-back

A plain describe answers from the resolution's own DescribeTable (`ResolvedTable.described`) while the location still
holds that table (`require_held`); one pinned to a version or asking `with_table_uri` describes again and answers for
the name off that describe (`require_described_at`). What a committed write reads afterwards
(`tables.versions.readback_of` on the commit's own handle, `read_version_and_schema` for a commit whose transaction
the catalog did not stage and for the table an ExistOk create kept) is unguarded: a 409 after a commit would make a
retry commit twice.

## Overwrite and merge flags

An `Overwrite` create writes at the table it asked `can_overwrite` on, and one whose door found no table creates in Create
mode, so a table created under the name meanwhile answers TableAlreadyExists rather than being overwritten without
`can_overwrite`. The catalog has no by-name open; a test arranging a table by its name opens through
`services/catalog/tests/tables_by_name.py`. The merge reads each `*_filt` as its clause's own condition and
`when_not_matched_insert_all` as false when absent (`spec.yaml`), on main as on a branch; the `dir` backend's native
merge reads an absent insert flag as an insert.

## What the guards leave open

Residual, stated: a write through a handle can land between its guard and Lance's commit, and reach another table only
where a registered location is deregistered and registered again in that window; a native write can reach another
table only where a drop and a create land between its guard and the backend's own resolution of the name, one describe
later; a native read's answer is kept only where, after it, the name resolves to the location under the row at the
revision the resolution read (`table_claims._same_table`), and the name leaves a location only by a drop, a rename or
a deregister, each of which moves that revision. Pinned by
`services/catalog/tests/test_a_door_acts_only_on_the_object_its_name_resolved_to.py`, which lands a drop and a
re-create after the router authorized each door, and, on a handle write and a native read, a recoverable drop and a
create, and a deregister and a register at the same location.

## A namespace door acts on the namespace it identified

A namespace door reads its namespace through `objects.identify_namespace(resolver, …)`, the uuid the router judged,
and asks `hierarchy.require_namespace_as_identified` before it acts (409 code 14 once the name holds another); the
same file races its drop, protection and policy doors, and a cascade raced before it raises its fence. A cascade asks
again as its walk reaches each namespace: the recoverable one compares what it describes before each drop with the
uuid it listed, the destroying one re-reads its root before the root's drop.

`objects.standing` reads afresh, for a walker under an authorized container and a door confirming after its write.
Residual, stated: the backend drops a namespace by name only (`DropNamespaceRequest` has no identity condition,
`lance_docs/ns_catalog/spec.yaml:2600`), so a drop and a create landing within the one read before a native drop still
reach the new namespace at each descendant a cascade drops.

## Listings judge their own candidates

Every listing judges its own candidates on their uuids and fills its page (`visible_pages.judged_rows`). One request
judges at most `visible_pages.MOST_JUDGED` candidates (1,000), so a page may be short or empty while a `page_token`
follows, and a reader stops only where there is no token. The token is the key the listing stopped at, which may name
a hidden object, so it is sealed (`catalog.api.pagination.ListingTokens`, under a key derived from the commit-id key;
two listings whose key is only a uuid, `maintenance/due` and `labels/objects`, answer it as it is).

`GET /v1/table` and a namespace's `table/list` answer names alone, so they ask `can_see_name`, which a lock manager holds on
every table of the project (`visible_pages.table_name_relation`). With `include_declared=false`, which tells whether a table was
ever written, and under a permit they ask `can_get_metadata`, as every listing that answers more does. No other door asks
`can_see_name`: a lock manager is refused a listed table as an absent one (404). A listing that gains a field asks
`can_get_metadata` again. Pinned by `services/catalog/tests/test_a_project_locks_what_it_holds.py`.

The listings whose candidates may mostly be hidden (the root, a container's namespaces, `GET /v1/table`,
`/management/v1/tables`, `/warehouses`, `/projects`, `/maintenance/due`) first ask for OpenFGA's list for the caller
(`visible_pages.seen_by`), used where `fga_reads.whole_object_list` judges it whole (answered before
`auth.fgaListDeadline`, which the chart holds equal to OpenFGA's own and the catalog's OpenFGA client carries, and
under the 1,000 cap). A listing of projects, warehouses or namespaces is decided by that list (`among=`); one of
tables is only narrowed to it and still checks each table it serves (ADR 0237). A list that stopped at its deadline is
a 503 wherever it would decide. Under a permit no list is asked for: the candidates are what the permit names and what
lies beneath or above it (`catalog.api.authz.permitted`).

## The one page of the table listings

`GET /v1/table` and `/management/v1/tables` share one page (`catalog.api.table_pages`), read from the rows not
dropped: a row owing a create, register or deregister is looked up by its name, once the caller is found to hold the
listing relation on it, and answered only while that name opens this row's table, with authorization off too; no other
row costs a store request. `include_declared=false` reads the storage of the tables the caller may see, here and in a
namespace's listing (`judged_rows`' `kept`, asked after the permission check).

Where the store can never tell (the bucket is gone, or refuses the catalog), these two leave an unfinished table out
and keep a settled one, each logged as `listing_unreadable_table` with `left_out`; an outage answers 503. A
warehouse's statistics look nothing up and leave the owing rows out. A page's names are resolved together: a table's
from its rows in one statement (`objects.listed_tables`), a namespace's from one read of its warehouse's index
(`objects.listed_namespaces`); `/management/v1/me` and the estate admin's raw ListObjects explorer call it too.

Grant, review and access answers carry `object` (the uuid object) and `name`; a control event's `object_id` is the
uuid object with `object_name` beside it.

## The figures of many tables

`POST /management/v1/tables/figures` (`catalog.api.table_figures`) answers the size, the rows and the last change of up to
100 tables named in its body. It reads the rows of all the names in one statement. A name one settled row holds is that
row's table and a name no row holds is `not_found`, neither asking the store; only a name whose row owes a step, or that
two rows hold, is resolved in its warehouse's index by itself. It asks `can_get_metadata` on all of them in one batch, and
opens each table it may show once, at most `MOST_READ_AT_ONCE` (4) at a time. A replica serves one such request at a time
while nine wait (`load_shed.figures_turns`), and refuses one more 429: the opens share the thread pool and the interpreter
with every other door. It opens with `DoorTable.open_before_held` and answers nothing it read until `require_held_as` has passed
on rows read afterwards, all in one statement, so the uuid it asked OpenFGA about is the table it read. The recorded sizes
are one statement too (`sizes.sizes_of`), and the newest version's time and rows come off the manifest the open loaded
(`versions.opened_version`), so no version is listed.

A hidden and an absent table are both `not_found`, and so is one whose warehouse is deleted during the request, and one
whose row owes a step while its store can never tell whether the name opens it (logged as `table_figures_unresolved`; the
table listings leave it out too). A table is `declared` only where the open's failure says that no version is there
(`reads_as_absent`) and the database knows of none it held (`commit_rows.known_to_hold_versions`): no row of it in
`sjobod.committed_files`, and none in `sjobod.commit_marks`, which a register writes for the versions it finds. With
either, its files are gone and it is `unreadable`; a register of a location that holds no dataset leaves neither. A door
that writes records its files before its version lands, so a declared table may be `unreadable` during its first commit,
and a table whose record failed stays `declared`. A table is `unreadable` too where the store can never tell
(`table_pages.store_can_never_tell`) or Lance panics on its manifest; an outage is a 503.

A request keeps its turn until its reads have ended, also when one of them fails or its client leaves: a thread cannot be
stopped. One whose client left while it waited reads nothing.

## The decision door

A check-only service asks the decision door's `/management/v1/decisions/check` about objects by uuid, or about
`tables` by name: the door resolves each name through the request's `Resolver`, decides on the uuid and answers keyed
by the name, with the table's and its namespace's uuid only when allowed (a name naming no table, one in a quarantined
warehouse and one no uuid identifies answer refused).

What a caller is answered is its scope's: every object for one holding `can_decide_access` on the estate root,
otherwise each object it holds that relation on, which `decider` on a project or a warehouse confers on everything
beneath, granted at the project's or warehouse's access door; an object outside the scope is answered refused unasked,
as an absent one is (`tests/integration/test_a_check_only_service_decides_through_the_catalog.py`). Pinned by
`services/catalog/tests/test_a_grant_is_held_by_the_objects_uuid.py` and
`services/catalog/tests/test_a_listing_judges_its_own_candidates.py`.

## An object that records no uuid

An object that records no uuid holds no grant, and only the estate admin's deregister and a cascade of its namespace
or warehouse reach it. A table whose location no row holds raises `object_uuids.UnidentifiedTableError` (the spec's
`InvalidTableState`, 409 code 19) at every door that resolves it, and a namespace with no `sjobod.uuid`
`UnidentifiedNamespaceError` (`Internal`, 500 code 18: no door leaves one); both are `UnidentifiedObjectError`. Under a
permit neither is told: the name is answered as an absent one. A listing leaves it out and logs `listing_left_out_unidentified_object` at ERROR with its name and location, so it never
fails the listing for every caller.

`POST /v1/table/{id}/deregister` on such a table asks `can_deregister_unidentified_table` on the estate root in place
of `can_deregister` (`write_doors._rung_check`) and refuses anyone else 403; the door detaches the `__manifest` row
and announces `table_deregistered` naming it `table:<name>` with no `object_uuid`. A keyed deregister records its
answer on its claim before the detach, the object captured being the name's address, so a resend whose name now holds
nothing is asked the estate verb again and answered what the first answered. It emits no lineage marker, since an
output no uuid names names no object any grant reaches. A namespace that records no uuid has no such door.

Beneath a lock such a table stays where it is. OpenFGA cannot be asked about it, so the recorded places are
(`locks.refuse_beneath_a_place`, `locks.lying_on`): the deregister, a cascade that lists it, and a register of its files under
another name (`table_register._refuse_files_beneath_a_lock`, which reads the warehouse's index only where a lock lies in the
warehouse) are each refused 403. Pinned by `services/catalog/tests/test_a_project_locks_what_it_holds.py`, and the rest by
`services/catalog/tests/test_the_estate_admin_deregisters_a_table_no_uuid_identifies.py` and the listing test above.

## The one id-shape rule

The `\Z`-anchored `CONTROL_ID_RE` (`catalog/core/identifiers.py`) is the ONE id-shape rule: Python's `$` also matches
before a trailing newline, so a `$`-anchored copy would admit `"acme\n"`.
