# Projects, administrators, grants and OpenFGA

Who administers and reads a project, the order in which grants are written and revoked, what repairs a ghost, and the
authorization store. What git declares is `declaration.md`.

## A tenant exists when its row does

A tenant EXISTS when its row does — not when a warehouse implies it and not when FGA holds tuples for it.
`POST /management/v1/projects` writes the row AND the `project#admin` tuple (the creator's; a machine identity names
the person in `admin` and is never admin itself, `object_grants.project_admin_for`; a service account's subject is
never a person, `is_person_subject`) in one operation (gated on `can_create_project` at the estate root, the estate
admin's; a create with `managed_by: git` asks `can_declare_projects` there instead, the Sjöbod operator's verb, seeds
no admin and marks the project as git's, ADR 0235), which is what stops existence and permission drifting apart.

## A project always keeps an administrator

A project always keeps an administrator (ADR 0213): who administers a project is every person its `admin` tuples
reach, directly or through nested roles (at most 10 in a chain and never in a ring, `project_admins.MAX_ROLE_CHAIN`)
(`catalog.services.project_admins.Administration`, read from the project's tuples down, each role once), never a count
of `admin` tuples, since a role holding `admin` may reach nobody.

Every change to a project's `admin` tuples or to who is in a role goes through `project_admins.confer` or
`project_admins.withdraw`: the members door, the role doors' assign and unassign, a role's ending, the offboarding
door and the declaration converge. Each judges the administration it read and commits in ONE Write that moves
`project#admin_revision` (`revision:<n>` to `<n+1>`, a bookkeeping relation no permission reads) without ignoring
duplicates (`fga_writes.commit_unless_changed`), so of two overlapping changes one commits and the other reads again
and judges again; a refused Write is a 400 on the memory datastore and a 409 rollback on a SQL one. A removal after
which the project's `admin` reaches no person is refused 409 code 14.

## Filling a role that confers

While a project's `admin` reaches a role, filling, emptying or ending it asks `can_grant_admin` on that project (a
refusal answers the role's 404), so a `security_admin` makes and unmakes no admin by nesting. Filling (`confer`, never
`withdraw`) asks the same way for `security_admin` and `role_creator` held on a project by the role or one it is
nested in (`can_grant_security_admin`, `can_grant_role_creator`), which only an admin grants; `member` and the data
rungs are the filler's to hand out.

The raw tuple editor skips both, but keeps a role in its project and a chain within the bound.

## Offboarding a principal

The estate admin's offboarding door, `DELETE /management/v1/access/principals/{principal}`, revokes every tuple naming
a principal (read type by type), refuses 409 code 14 before revoking anything while the principal is the last person
any project's `admin` reaches, refuses 400 code 13 the caller and every principal whose grants git declares (one
holding a rung on the estate root other than a machine role, or a warehouse `maintenance` tuple, which only the
catalog's own seed and its declaration converge write, the accounts the catalog's settings name, and any principal the
mounted declaration names, the operator's account among them; judged on the tuples and the declaration, so the catalog
names no client), and revokes a machine role on the estate root (a relation only a user holds directly,
`fga_model.machine_relations`) like any other grant: the declaration grants one only to the release's own accounts,
and any other holder was granted it at a door, or past the catalog where it is one of `declaration.NAMED_BY_GIT`. It records the principal as a row of `sjobod.principals` in the
catalog's database (ADR 0230; `INSERT ... ON CONFLICT DO NOTHING`, so a re-run or a racing second request answers the
first deletion's row; `GET` on the same path reads it), answers `revoked` as the tuples it removed and emits
`principal_deleted` (signed by the catalog; its announcement's evidence is `PrincipalRecorded`, judged landed by
reading that row), on which a notifier erases what it keeps for the person.

The transaction that records the deletion also ends every standing permit the principal gave or was given
(`permits.end_those_of`) and owes a `permit_ended` for each, then the `principal_deleted`. The door publishes none of them:
the relay sends them in the order they were owed, so no ending, an earlier one still owed included, follows the deletion
at which a notifier erases the person. A permit's make takes both principals' `hold_principal` locks and refuses an
offboarded one, so none is made beside an offboarding.

The reconciler's tuple scan skips bookkeeping relations. There is no bootstrap exception in warehouse-create: one
door, and a warehouse-owner cannot ride a create into project admin.

## Who reads a project

A project is read by the callers its list shows it to: the list answers the estate admin (`can_list_all_projects`)
every tenant and anyone else the projects they hold `can_get_metadata` on (`projects.list_projects`): a `member`, a
`role_creator`, `modifier` or `describer` there, and whoever sees something beneath, through the project's `child`
edge.

`GET /management/v1/projects/{id}` and its `/commits` decide over `can_list_all_projects` on the estate root, then
`member`, then `can_get_metadata` (`projects.readable_project`), so the trail holds one ALLOW naming the door that
opened the read, or for a caller holding none, who is answered the missing project's 404, one DENY on the project
naming all three in `audit.any_of`. A caller let in by `can_get_metadata` alone is answered in part
(`projects._answered`): the warehouses it sees, `admins` and `protected_by` null, and every page of its commits
`complete: false`.

What describes the project as a whole stays on `member`: `/me`, its label definitions, its roles. A DENY stands where
a request, or a named part of a batch, was refused for what its caller may do. A refusal on another ground records
none, and neither does a check whose "no" only narrows an answer or sends the request on to another check
(`decisions.holds_any`, `declared.declares`). Pinned by
`services/catalog/tests/test_a_project_is_read_by_those_its_list_shows_it_to.py`.

## A namespace create writes its grants first

A namespace's create door files its `namespace_created` announcement, then writes its owner and `parent` edge, then
the namespace, under the uuid it minted (`object_grants.seed_namespace_before_write`): a seed that fails has written
no namespace, a create the backend refuses or an ExistOk that keeps one takes the grants back
(`take_back_unless_namespace_stands`), and a door killed after its seed and before the namespace leaves an owner and a
`parent` edge on a uuid no object holds, with its filing still `intended`.

The inverse `child` edge, the one tuple that shows the parent to whoever holds a rung beneath it, is written only once
the namespace stands (`name_namespace_child`). Where OpenFGA does not answer that write the create still answers 200,
and its filing stays for the relay, which writes the edge and then announces the namespace
(`Filing.leave_to_the_relay`).

## A revoke deletes the child edge first

A revoke deletes the `child` edge first and the `parent` edge last (`fga_writes.revoke_object_tuples`); an object
under a container the same subtree walk is ending keeps it until its rungs are gone instead, since that edge is what a
re-issue finds it by and it lends sight only of the dying container.

A removed subtree's walk cuts its root's edge on a parent it is not ending before anything else
(`object_grants.end_removed_subtree`, `fga_writes.cut_reach`), the warehouse delete's included: a re-issue of that
delete finds a root an outage stopped by the root's `parent` edge on the warehouse, the last tuple a revoke deletes
(`object_grants.orphaned_children`, an OpenFGA read by that user). So an outage that stops a create or a revoke after
its first delete leaves tuples that lend no sight of anything standing; one that refuses the very first delete leaves
the edge and the grants as they were, and the door answers 503.

## Ghost namespaces: the claim

The tuples such an outage leaves are a `ghost_namespaces` finding, which the drift repair ends only where
`maintenance.driftRepair` is true and `maintenance.driftRepairDryRun` false; otherwise it is reported each audit, and
a dry run lists the objects the audit found, unjudged. The ghost door first CLAIMS every namespace in the trees it
judges, in one transaction in uuid order (`catalog.services.namespace_judgements.claim`, step `judge` on its
`sjobod.governed_objects` row, a bare row inserted where none stands, revision 0032): the claim lands only on a row
that is live and owes nothing, and a namespace it does not land on is kept, with the reason. Then it reads the
evidence: the create filings on every candidate in one query (`events_owed.filed_on_each`; one `intended` keeps the
namespace) and the index at every root the catalog serves on a fresh session (`lakehouse.records.namespace_index`,
read whole or the revoke is refused); a uuid an index records is kept.

No door can take a namespace out of an index and put it back while the claim stands, because each door that could
refuses or waits on a claimed row (the module docstring of `namespace_judgements` argues it door by door): a drop's
mark requires the row to owe nothing (`trashing.mark_dropped`, 409 code 14), an undrop and the trash's release and
expiry need a dropped row, which a claimed one is not, and a label's attach or detach refuses a claimed namespace (409
code 14). So a drop or a label write on a namespace answers 409, retryable, while a ghost request judges it: for at
most one request, which acts only within `namespace_judgements.HELD` (a minute short of the lease) and withdraws its
claims in one statement as it returns (`grant_reconcile.judging`), deleting a row its claim inserted that still holds
nothing and clearing the step otherwise.

## Ghost namespaces: how a claim ends

A claim its request left (a pod that ended mid-request) is withdrawn the same way by the catalog's timer
`catalog-owed-steps` once it is past `request_lease.LEASE`, and it ends nothing: the row is the arbiter, since a ghost
namespace's ending deletes its row only where the request's claim still holds it (`namespace_judgements.end_claimed`,
`object_endings.end_judged_namespace`) and its cut is made with that row locked (`hold_claimed`); the clock (`HELD`,
taken as the claim commits) only stops the request early, and evidence read past it judges no namespace gone.

A `table:`/`namespace:` id that is not a uuid's canonical spelling is kept, never ended
(`grant_reconcile.minted_uuid`, `UNMINTED`): every row is keyed by the canonical spelling, so another reads as no row.
Tables keep their own judge: a table's grants are kept while its row stands.

## Ghost namespaces: what one request ends

Maintenance's report only finds candidates (`drift_sources._read_standing_namespaces`: one read of the rows, one of the
indexes); the door decides. The door reads the trees of the namespaces asked for, at most `limit` namespaces of them
(`object_grants.read_ghost_trees`; one past the bound waits, with every namespace above it), and judges every object
in them once (`GhostEnding`): a ghost is ended as the door that removed it would have ended it, what the catalog keeps
under its uuid first (`object_endings.end_what_it_keeps`), then its grants; a ghost namespace with every ghost its
`child` edges name, depth first, each object once, and kept, with the reason among `kept_by_the_catalog`, while one of
them stands.

Every object ended counts against the request's `limit` (maintenance sends `driftRepairMaxPerTick`), and every object
it leaves is answered `deferred`. A table in the trash, or one a destroying drop left to the purge, keeps a ghost
namespace above it until the trash's release or the purge ends the table. A table whose namespace is gone and whose
row stands is not the repair's: an operator reads it in that reason.

## A create lands only in the namespace it was authorized on

A create lands only in the namespace it was authorized on: the router authorizes on the parent's uuid and the backend
records the object by name, so once the row stands each door reads the parent's uuid again
(`object_grants.require_parent_as_authorized`: create and declare as `tables.creation.declare_table`'s
`after_register`, register and the namespace door after their native call) and, where a drop and a re-create left
another namespace under the name, or the parent cannot be read, removes what it recorded and takes its grants back.

A changed parent answers 409 code 14 (`ParentChangedError`, which an ExistOk create never reads as a race it lost); an
undo the store refuses answers 503 `PartiallyAppliedError` naming what stands and its remedy. Pinned by
`services/catalog/tests/test_a_create_lands_only_in_the_namespace_its_request_was_authorized_on.py`.

## OpenFGA rejects a bare-type Read

OpenFGA rejects a bare-type Read. `read_tuples(obj="project:")` with no user is HTTP 400 (*"the object id and user
cannot be empty"*), and the wrapper reports it as `ServiceUnavailableError` — so it presents as a permanent outage on
a healthy server. To enumerate by type, read the WHOLE store unfiltered and bucket client-side; governance tuples are
admin-frequency, and a real estate fits in one page.

## The drift doors: the census and the repairs

Maintenance holds no OpenFGA credential (ADR 0197): its drift reconciler reads the grant census and asks for its
repairs at `/management/v1/grants` (`GET /census`, `POST /ghosts/revoke`, `POST /tenancy/rebuild`,
`POST /links/rebuild`; `api/v1/endpoints/grant_reconcile.py`, judgement `services/grant_reconcile.py` and, for a lost
link, `api/authz/link_repair.py`; `docs/OPERATORS.md`, "Why a link repair cannot race another request", argues each
request that could, so change it with their write order), each asking `can_reconcile_grants`, which only the
`reconciler` estate role opens. The census leaves out the deployment's own objects, and the catalog judges each
candidate again on its own reads.

A lost link is asked for from `unlinked_objects` and from `ungoverned_tables` (a table with no tuple at all; its own
grants stay lost), and an object linked to another container never is (`repair.plan_links`). The census reads the
whole store page by page, keeping one count per object (a project's `child` tuples left out, or one that lost its
admin would count as held, and so is what grants nothing, `fga_reads.NOT_GRANTS`, a lock on an object among it) and the
link tuples of each warehouse, table and namespace, bounded by time, not pages: the
catalog's request deadline (300 s; 5.5 ms a page of 100 tuples on the dev store, measured, so about 54,000 pages). It
ends as a 503 (code 17) on a page OpenFGA does not answer, on a continuation token it hands out twice, or when that
deadline passes before the last page (`fga_reads.census`, log `openfga_census_deadline_passed`); maintenance then logs
`reconcile_source_unavailable` (source `fga:tuples`), its `reconcile_report` lists the eight categories built on the
census as unavailable (`ghost_projects`, `ghost_warehouses`, `unreferenced_projects`, `untenanted_warehouses`,
`ghost_tables`, `ghost_namespaces`, `ungoverned_tables`, `unlinked_objects`; their `maintenance_drift_items` series
keep their last count, `sjobod.drift_counts`), and the expired-trash purge waits, since five of the eight are not in
`purge.UNREAD_BY_THE_PURGE` (`ghost_namespaces`, `unlinked_objects`, `untenanted_warehouses`, which judge only
grants).

No alert names it. `READ_MAX_PAGES` bounds one object's or one subject's read alone. Maintenance waits for the census
and for a ghost's revoke up to the same deadline (`catalog_request_deadline_s`) and a small margin past it
(`_PAST_THE_CATALOGS_DEADLINE_S`), so the catalog's own deadline answer arrives first; every other door ten seconds.

## The authorization store and its migrations

The catalog is the one creator of the authorization store, and every replica boots as it: the listing of the stores
named `lance-catalog` and the create run under the advisory lock of that name on the catalog's database
(`row_locks.store_work`, carried by `auth_lifespan.Publisher`, which cannot be built without an order), since OpenFGA
keeps no store name unique. The create is sent once, on a client that retries nothing, and a create that fails is
followed by one more listing, so a create OpenFGA committed whose answer a gateway lost is found, not repeated.

A replica that waits out the lock ends its boot with `StoreWorkWaitedOutError`, and its restart finds the store. The
same order, keyed by the store's id, holds the store's tuple migrations to one replica at a time
(`lakehouse.governed.auth.tuple_migrations`): after the model is published and before the pod serves, the boot runs
each migration the store does not record and records each that ran to its end as
`tuple_migration:<id>#tuple_migration` on the estate root, so a restored or replaced store is judged by its own
record.

A migration that fails records nothing and ends the boot; one that skips a step for an input the publisher lacks (the
former lineage account, named from `<release>-sa-catalog` in `LANCE_OWN_ACCOUNTS`) records nothing, logs
`openfga_tuple_migration_step_skipped`, runs no later migration (they wait, named in its `waiting`), and the boot goes
on.

## Filling an estate

Projects, warehouses, roles and grants are what git declares in `deploy/tenants/`, which `make k3s-tenants` applies and
the operator reconciles. Tuples written straight to OpenFGA make projects no registry knows ("ghost projects"). Whatever
creates objects through the doors goes in hierarchy order: `POST /management/v1/projects` →
`POST /management/v1/warehouses` → `POST /v1/namespace/{warehouse}${ns}/create` →
`POST /v1/table/{warehouse}${ns}${table}/declare` → a project's roles and their assignees →
`POST /management/v1/access/tuples` last.
