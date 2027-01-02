# The catalog's database: what each row holds, revisions, restore

Schema `sjobod` (ADR 0230). The rows of projects and warehouses are `warehouses.md`; the events owed are
`commits-and-announcements.md`.

## The database and its pool

The catalog's governance records are rows of its own Postgres database (`catalog`, schema `sjobod`, ADR 0230). The
pool is the library's, `lakehouse.database`, since the catalog and maintenance both open one, each as its own base
role and application name (each new connection reads the role's `username` and `password` from
`SJOBOD_DATABASE_CREDENTIALS_DIR`); the schema is the catalog's: `catalog.core.rows` (the SQLModel tables),
`catalog.core.schema` and `catalog.migrations` (Alembic, revisions `r<NNNN>_<what>.py`, grants in the revision that
makes the table, no downgrades).

A pass reads the policy governing its table in one query from its own thread through `Database.read_blocking`, which
runs the read on the pool's loop; a database that does not answer decides nothing, and the pass is tried again. A door
reaches the database only through `Database.reading()` / `writing()`: one transaction on one pooled connection a
request path, passed down to every query, committed before the door announces and before it answers; a second open in
the same context is refused (`SecondTransactionError`, 500), and a database that gives no connection or does not
answer is 503 code 17.

A query that can race states its outcome (`ON CONFLICT`), never a generic catch of a unique violation. A table's
commit does not move: the manifest's put-if-absent stays its commit point (ADR 0230 §3), and that conditional-put
primitive is proven live by the `cas`-marker e2e suite `test_object_store_cas_e2e.py`: a conditional PUT's pre-flight,
one key contended 8-way, and Lance's own manifest commits contended 8-way.

## Table data

Lance datasets on object storage (rustfs)

## Principals' offboarding records

Rows of `sjobod.principals` in the catalog's database (`catalog.core.rows.PrincipalRow`): written once, never updated
or deleted; the catalog's role holds `SELECT, INSERT` on the table and nothing more

## Protection and trash columns

Rows of `sjobod.governed_objects` in the catalog's database (`lakehouse.records.governed_objects.GovernedObjectRow`,
revisions 0011 and 0012): one per object whose protection was ever armed, that a drop marked (an undrop returns it to
a live object's), or that holds a hidden branch's row (`sjobod.hidden_branches`, its child under `ON DELETE CASCADE`),
keyed by the uuid the catalog minted for it, `protected` and `protected_by` set together (a check).

The arming door writes protection in the transaction that owes the event announcing it, the guards read it (one query
for a cascade's subtree) and the object's ending deletes the row; no row is an unprotected, live object (ADR 0230
§13). The trash columns (`dropped_at`, `deadline`, `dropped_as`, `location`, `namespace_uuid`, `cascade`,
`properties`, `residue`, `drop_id`, the owed step `owed_step`/`owed_by`/`owed_since`, `released_at`,
`refusals`/`refused_at`/`refusal`) are written only by `catalog.services.trashing` and read through
`lakehouse.records.trash`; maintenance holds `SELECT` on the table and nothing more

## Roles, contracts, policies

Rows of `sjobod.roles`, `sjobod.contracts` and `sjobod.maintenance_policies` in the catalog's database
(`catalog.core.rows.RoleRow` and `ContractRow`; `lakehouse.records.maintenance_policies.PolicyRow`, the library's
since maintenance reads it): each written only by the catalog's role, through its doors, which validate what they
write, so no row is unreadable; maintenance's role reads the policies and writes only its own due list and cadence
stamps (`sjobod.maintenance_due`, `sjobod.cadence_stamps`).

A table's contract and policy and a namespace's policy are keyed by the object's uuid and ended with it (the policy by
`catalog.services.object_endings`; the contract, the due row and stamps by their foreign key's cascade); a role delete
locks its row, revokes its grants and then removes the row, so a failure leaves a grant missing, never one too many, and
a grant to the role, a member or an owner holds that row while its tuple is written (`row_holds.standing_while_granted`),
so none outlives the role. A role names its project by a foreign key, and the role and label doors hold the project's row
while they write (`projects.require_held`), so a project deleted meanwhile answers them 404

## Provenance

Rows of `sjobod.provenance` (one an announced commit: run, job, author, the `person` and `permit` it was made under, both or
neither (revision 0052), table, ref, incarnation, version, inputs as JSONB; `SELECT, INSERT`), `sjobod.provenance_links` (one a pair of tables, confirmed by a commit or a clone's
registration, never deleted; `SELECT, INSERT, UPDATE`), `sjobod.provenance_declared` (one row a pair of tables a door
declared before a commit, never deleted; `SELECT, INSERT`) and `sjobod.provenance_tables` (where each named table was
last seen, and the `project` of its warehouse with that project's `created_at` in `project_created_at`, revision 0050, both
written once and only while the table's row stands and owes no step;
`SELECT, INSERT, UPDATE`) in the catalog's database, revision 0008 (0009 makes the declarations one row a
pair, indexed by input for erasure's walk; 0010 indexes `sjobod.provenance` by table and `recorded_at`, the commit
reconcile's one read a table), the one seam `catalog.services.provenance` (ADR 0231).

A commit's row and links are written with the event it owes, a commit having both or neither; a clone's links by its
admission. An erasure's walk reads the links and the declarations together

## A table's location, data directories, base record

A table's location (`claimed_path`, one row per place, none containing or beneath another) and the name step a door
owes (`owed_step`) are columns of its `sjobod.governed_objects` row (`lakehouse.records.table_rows.TableRow`); each
data directory it registered is a row of `sjobod.data_directories` (`DataDirectoryRow`); its base record, the foreign
bases it may declare keyed by its location, is `sjobod.base_records` with `sjobod.base_entries`
(`lakehouse.records.base_registry.BaseRecordRow`, `BaseEntryRow`)

## Hidden branches, clone endings, labels, locks

Rows of `sjobod.hidden_branches`, `sjobod.clone_endings`, `sjobod.label_definitions` and `sjobod.labels`
(`catalog.core.rows.HiddenBranchRow`, `CloneEndingRow`, `LabelDefinitionRow`, `LabelRow`). Where a lock lies and whom it lets in are
rows of `sjobod.lock_places` and `sjobod.lock_holders` (`LockPlaceRow`, `LockHolderRow`, revision 0053, the one seam
`catalog.services.locks`): a place is a namespace by name, a table by uuid or the files of an ended table by path,
and keeps its definition from being deleted. Files have no key to their warehouse, which they may outlast, and no definition
once their lock's project is deleted. A holder goes with its project or its definition. The locks a project expects and its
gate are columns of its own row (`sjobod.projects.expects_locks`, `gate`, `gate_shut`), and the namespaces git says a lock lies on
are `sjobod.label_definitions.declared_places`, empty unless `managed_by` is git (a check)

## Erasure

Rows of `sjobod.erasure_obligations` (kept past the table's end, as the record of a request) and
`sjobod.erasure_releases` (`catalog.core.rows.ErasureObligationRow`, `ErasureReleaseRow`)

## Maintenance's rows

Rows of `sjobod.maintenance_due`, `sjobod.cadence_stamps` and `sjobod.maintenance_outcomes`
(`lakehouse.records.maintenance_due.DueRow`, `lakehouse.records.maintenance_policies.CadenceStampRow`,
`lakehouse.records.maintenance_outcomes.OutcomeRow`: when the pass ran, whether it failed or declined, the step and
the failure's class or why it declined, never a message, how many in a row failed, and when the last pass that removed
anything ran, with its versions and bytes; revisions 0036, 0043 and 0047), maintenance's own, each deleted with its
table's row; the catalog serves the last pass at the table's tasks door

Rows of `sjobod.drift_counts` (`maintenance.services.drift_counts.DriftCountRow`, revision 0048), maintenance's alone
(`SELECT, INSERT, UPDATE`; the catalog holds no grant): a report writes the categories it checked and leaves the rest
as they were (`reconcile._publish`), and every worker replica reads them once a minute into `maintenance.drift.items`
(`tasks._export_drift`)

## Principals' profiles

Rows of `sjobod.principal_profiles` (`catalog.core.rows.PrincipalProfileRow`, revision 0035): the name and email a
principal's own verified token gave at `GET /management/v1/me`, at most once a quarter hour, and at once where the row
lacks one the token gives, its kind derived from its idp id; read by `POST /management/v1/principals/search` (the text
in the body, off every access log and span) for a caller who may grant somewhere
(`door_gates.require_may_grant_somewhere`); and by `POST /management/v1/principals/names` (keys in the body), a name
shown only where its key already is: to the principal itself, the estate admin, a role's assignee to a caller holding
`can_list_roles` on the role's project and a member to a caller holding `can_read_assignments` there, and whoever
committed to a table, or gave the permit it was written under (`sjobod.provenance.author` and `.person`, indexes
`provenance_by_author`, revision 0049, and `provenance_by_person`, revision 0052), to a caller holding `can_read_data` on it,
and who gave a permit that covers an object in a project to a caller holding `can_administer` there, every other key answered with no name; the offboarding door nulls the name and email in the
transaction that records the deletion, both it and a sighting holding the principal's advisory lock
(`principal_profiles.hold_principal`), and the search reads a principal holding a deletion record as having none

## Permits

Rows of `sjobod.permits` and `sjobod.permit_objects` (`catalog.core.rows`, revision 0051, the one seam
`catalog.services.permits`). The catalog's role may update the three ending columns alone, so nothing lengthens a permit.
An object's row keeps its uuid, its name at the make, and its project with that project's `created_at`, so a project made
again under an old id shows its administrators nothing old. The timer `catalog-permit-expiry` deletes a permit 91 days after
its make, in batches; the audit trail keeps what it was. Maintenance holds no grant on either table.

## Timer windows and idempotency keys

Rows of `sjobod.timer_windows` and `sjobod.idempotency_keys` (`catalog.core.rows.TimerWindowRow`, `IdempotencyKeyRow`)

## The records about a commit

Rows of `sjobod.commit_authors`, `sjobod.commit_pending`, `sjobod.commit_marks` (revision 0037,
`catalog.services.commit_rows`, the catalog's alone) and `sjobod.committed_files` (revision 0038,
`lakehouse.records.committed_files`: the catalog inserts, maintenance reads and deletes) and the holds of a table's
history in `sjobod.history_holds` (revision 0039, `lakehouse.records.history_holds`: the catalog and maintenance each
take, renew and release their own), and each ref's commit turn in `sjobod.commit_turns` (revision 0040,
`catalog.services.commit_turns`, the catalog's alone), each a child of its table's `sjobod.governed_objects` row under
`ON DELETE CASCADE` (ADR 0230 §4); maintenance keeps no copy.

No record of the catalog's is on the object store: `reserved_segments` names only what the namespace backend and a
distributed write keep there (`__manifest`, `_staging`)

## Authorization

OpenFGA, on the platform's Postgres (the `postgres` fixture in development)

## A revision is expand/contract

A revision is expand/contract (ADR 0230 §11). The release's migration Job (`python -m catalog.schema migrate`) and the
Deployments are applied together, and the previous release's pods keep serving against the new schema until they are
replaced (`maxUnavailable: 0`; a pod checks the revision only at boot), so a revision keeps the previous image
correct: a new column nullable or defaulted for one release, nothing it reads or writes dropped, renamed or retyped,
no key its `ON CONFLICT` or reads rely on changed, a new value of a closed set (`CHECK`, a `Literal` a row is read
into) taught to readers a release before a writer writes it, and each contract step one release later.

A contract step raises the schema's floor: the revision file declares
`serves_from = "<oldest image head still right>"` (none for an expand-only revision), which the migration writes to
`sjobod.schema_floor` in the same transaction (`catalog.core.schema.record_floor`). A starting pod and the migration
Job accept a schema ahead of their image when the floor is a revision of the image's own chain
(`catalog.core.schema._judge`), so a restarted previous-image pod and a rollback to an image at or above the floor
start when that image carries revision `0033` or later (an older image has no floor code and refuses every schema
ahead of it); one below the floor refuses, naming it.

## The lanes that prove a revision

`make schema-compat` (`.dagger/schema_compat.go`) runs the previous release's image (the commit
`deploy/upgrade-from.yaml` pins) through its own lifecycle e2e against this tree's schema, and restarts it. It fails
only a revision that breaks what that module drives (namespace and table create, insert, read, update, tag, drop,
authentication off); its restart has only taken the refusal branch (the pinned image predates the floor).

`make upgrade-from-previous` (`.dagger/upgrade_from_previous.go`, `scripts/upgrade_from_previous.sh`, client
`tests/e2e-py/upgrade_from_previous.py`, not collected by pytest) installs the pinned release on an empty k3s with
auth on, seeds through its doors (versions, a tag, the trash, a role and its assignee, direct grants, a label, a
contract, provenance), upgrades with `helm upgrade --reset-values --wait --wait-for-jobs` while the maintenance
worker's rollout is paused before it and the catalog's at its first new pod (catalog at 2 replicas: two old pods and
one new serve together; only old maintenance pods run, since an audit firing goes to any replica).

Through one catalog pod of each image it drives reads, an insert, a grant, a commit naming its run and input, and (new
pod) an undrop and a drop, each read back through the other pod: grants compared holder by holder, the commit at the
provenance and upstream doors. A member of a provenance, upstream or trash answer that only the new release has passes
while it is null; one with a value, and one the new release no longer answers, is a difference. It keeps an old
maintenance pod's audit on the new schema, and fails on any ERROR line or record-not-written event (`event_not_owed`,
`provenance_not_recorded`, …) in a held pod's log since the Job, because an old pod's commit answers 2xx when its rows
were refused. Then it verifies through new pods alone (undrop included, the estate declaration's tuples held) and
compares both later audits with the one after the seed, and places a lock on a table the old release made: its head, its first
version, its tag and a registered clone. It does not see a value a new pod holds only inside its own door
(`0032`'s `judge`), nor what a door it does not drive, the converge or a timer writes; 10 m 4 s warm on aarch64.

Both lanes report a break after the push, since rows go to `main` without waiting for CI.

## A revision that moves rows ships a test

A revision that moves or rewrites rows ships a test that starts from a database populated at the revision before it,
which nothing but review enforces: the test calls `postgres.database_at(postgres_database, "<before>")`
(`tests.postgres_server.PostgresServer`: the schema emptied, the database the migrator's, the revisions applied up to
`<before>`), writes its rows there as the superuser, then `postgres.migrate_to(postgres_database, "<revision>")`,
which applies exactly the one revision it proves; both go through `catalog.core.schema.upgrade`, the Job's own path.
It names both revisions literally and keeps them for good
(`services/catalog/tests/test_revision_0026_passes_each_tenants_converged_grant_to_the_declaring_identity.py`). The
amendment lists every revision that touches rows and why each is tested or owed no test.

## A restore is one point for four stores

A restore is one point for four stores (`docs/runbooks/RUNBOOK-restore.md`, ADR 0228 as amended): both databases and
every bucket taken inside the read-only window, after every credential vended before it expired (a maintain-tier
session can delete until then), so any instant of the window is the same state.

A store taken at another time is a degraded restore, never a restore point: an older one leaves rows naming bytes that
are gone, a newer one carries the commit reconcile's marks (`sjobod.commit_marks`, which a pass drops where one stands
above a ref's head) past commits the databases never recorded, which are then never announced and answer 404 at the
provenance door. The roles come from the platform's provisioning and never from a dump, then a forced new database
credential for every consumer and a rollout of every pod.

A commit's run id and envelope id are derived from its transaction's uuid as well as its version
(`catalog.core.commit_ids`), so a commit that takes a discarded commit's version number after a restore is announced
under an id of its own. In production the steps are the platform's tooling (`pg_dump`/`pg_restore` against
`postgres.externalHost` as its DBA, a copy of every bucket with its tags by the store's administrator, accepted by a
read-back equal by key, size, SHA-256 and object tags).

`scripts/estate_backup.sh` is their development and lane form, refusing any cluster but the development fixtures'
(`pg_dump`/`pg_restore` per database in the fixture's pod as its superuser; per bucket `aws s3 sync` out, an empty or
replaced bucket and `aws s3 cp` in, tags of the bucket and its objects, the read-back, as the fixture store's root).

`make backup-restore` (`.dagger/backup_restore.go`, `scripts/backup_restore.sh`, client
`tests/e2e-py/backup_restore.py`, not collected by pytest) proves the logical form: it seeds the upgrade lane's estate
on this tree, backs it up, writes more, replaces both fixtures with empty ones, restores, and requires the seeded
estate exactly, the post-backup writes gone, the discarded and the new commit at one version announced under two ids,
the declaration's tuples held, a lock with its places, holders and managers as backed up, writes working,
no new audit finding and no ERROR in a restored pod's log. Inside the window it also restores the two databases from different moments, each in
turn the newer, and requires that no place of either moment stands open. A
point-in-time restore of the server and a store snapshot are not drilled.
