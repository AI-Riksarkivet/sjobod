# The declaration: what git declares, and who converges it (ADR 0235)

`managed_by: git`, the Sjöbod operator's identity at the catalog's doors, the grant ledger and the estate's own
grants.

## Two parts

An install from git holds its tenants with no call to any door, in two parts. The tenants (projects, warehouses, a
project's roles, grants on a project, warehouse or namespace) are lakehouse resources (`sjobod.dev/v1alpha1`) the
Sjöbod operator (`operator/`) reconciles at the catalog's doors as the declaring identity; the development estate's
are `deploy/tenants/*.yaml` (`make k3s-tenants`).

The estate declaration (its administrators and its services' roles on the root) is the chart's ConfigMap
`<release>-catalog-declaration`, mounted as a volume at `LANCE_DECLARATION_FILE` so a change reaches the pod with no
roll, and converged by the catalog itself, since no other identity may grant the estate's first administrator or the
operator its role. The model is `catalog.services.declaration.Declaration` (`admins`, `roles`,
`permit_only`, `extra="forbid"`). `permit_only` (`auth.permitOnly`) is no grant and no tick converges it:
`catalog.api.permit_gate` reads it at each request of a machine account, refuses an account it names with 403 (audited
`permit_required`), and answers every machine account 503 while the file is unreadable (ADR 0244). What a request under a
permit is asked and answered is in `doors-and-errors.md` § A request under a permit.
People's other grants, namespaces and tables are never declared.

## The tick

The tick runs on the catalog's `catalog-declaration-converge` timer (`catalog.api.declaration_converge`,
`catalog.declarationConverge.periodSeconds`, 60 s), once a window whatever the replica count: each replica's loop
takes the timer's lock and claims the window on the catalog's database, and only the replica holding both runs it
(`catalog.services.timer_windows`). It releases what the declaring identity marked (only while git names none), then
converges the estate's grants, each step in `_attempt`, so one failure is logged (`declaration_converge_failed`),
counted (`catalog.declaration_converge.failed`, by `lance.catalog.step`) and leaves the rest; a file that cannot be
read as a declaration converges and releases nothing (`declaration_unreadable`).

A tick that changed or failed anything logs `declaration_converged` with what it did (`ConvergeTick`). Its actor and
subject are `catalog.api.declared.DECLARATION` (`system:declaration`).

## `managed_by: git` and the lock

`managed_by: git` and the lock. The declaring identity's create marks a project or warehouse `managed_by: git`
(`catalog.services.registries.GIT` in the row's `managed_by`; a warehouse's is written with its row by
`warehouses.add` and `warehouses.converge`), and `ProjectResponse.managed_by`/`WarehouseResponse.managed_by` answer it
(`git`, else `self`). `catalog.api.declared.refuse_what_git_declares` refuses a door's change, after that door's own
authorization, 403 code 15 audited `managed_by_git`: on a warehouse its plain re-`POST /management/v1/warehouses`
(whoever makes it but the declaring identity, a stack with no caller included), `deactivate`, `activate`,
`protection`, `managed-access/set`, `DELETE` and `release` (`changeable_warehouse`, `_set_warehouse_status`,
`_to_delete`, each through `declared.admit_change`), on a project its `protection`, `policy/set`, `policy/delete`,
`DELETE` and `release` (`administered_project`, `policies._project_whose_policy_changes`, `project_to_delete`, each
through `declared.admit_change`), and its plain re-`POST`, which would re-assert an admin (refused before the create
files what it announces, and again in `projects.establish`).

## The declaring identity

The declaring identity (ADR 0235). The Sjöbod operator's account holds `operator` on the estate root (`[user]` alone,
declared by the chart's `operator.enabled`), which computes one verb per kind it declares (`can_declare_projects`,
`_warehouses`, `_roles`, `_grants`), each asked on the root beside the object's own rung (`declared.declares`); it
holds no rung beneath the root. Locks are a role of their own, `lock_operator` (`can_declare_locks`), declared with
`operator.declaresLocks`; both roles are `declaration.NAMED_BY_GIT`, as maintenance's `reclaimer` and `reconciler` are. `declared.admit_change` is the one admission of a
change to an object that may be git's: marked, the holder of the verb passes; otherwise the object's own gate decides,
and a caller it admits to a marked object is refused the lock's 403. The declaring identity changes only marked
objects.

## A declared project

On a project: `POST /management/v1/projects` with `managed_by: "git"` asks `can_declare_projects`, seeds no admin,
inserts the row marked, answers a marked one as it stands, and refuses an unmarked one 409 code 2
(`registries.NotDeclaredByGitError`, nothing changed and nothing announced) unless `adopt: true` (`projects.establish`
with a `registries.Claim`); `GET` admits it on a marked project only; `POST .../release` clears the mark and keeps
everything else. A protection write lands only while the party its caller was admitted under still owns the
declaration (`set_protection(judged=)`, 409 otherwise).

## A declared warehouse

A warehouse's doors do the same under `can_declare_warehouses` (`WantedWarehouse.claim`; the row is inserted marked,
and `warehouses.converge` judges the claim against the row it locks and marks one it adopts): the declared create
seeds the project edge and the maintainers and no creator's grant, `GET` admits the identity on a marked warehouse
only, status and protection writes carry `judged=`, and `POST .../release` clears the mark, also on a warehouse whose
delete started and stopped (`warehouses.release`, refused 409 only while an attempt runs it), so its project's admin
finishes that delete.

## A declared role

A project's role carries the mark too (`sjobod.roles.managed_by`, revision 0024; `RoleCreateRequest.managed_by` and
`adopt`, `can_declare_roles`): the declared create inserts the row marked, or claims the standing role of that name
under its row's lock (`roles.claim_role`, answered 200 with its assignees, its description set to the create's, none
included). A declared role belongs to a declared project: the gate refuses another 409 code 2, the role's write
share-locks the project's row (`projects.hold_declared`), and the project's release, which writes that row first,
refuses 409 naming the declared roles it holds. It holds only people and declared roles (`_assignee` 400; an adopt of
a role holding an undeclared one 409 code 2; a release of a role a declared role holds 409 `holds`).

The converge's `_release`, which runs only while the declaration names no declaring identity, releases every declared
role in the transaction that releases the projects (`roles.release_declared`). And `_changeable_role` puts `assignees`
and `owners` (PUT, DELETE), `description` (PUT), `DELETE` and `POST .../roles/{role_id}/release` behind
`declared.admit_change`. `GET` admits the identity on a marked role only. Where a project's `admin` reaches a marked
role, or filling one reaches its `security_admin` or `role_creator`, the permit asks `can_declare_grants` on the root
in place of the project's `can_grant_*`; the self-elevation refusal and the last-administrator rule hold for the
identity as for anyone.

A role's `owner` is a stored relation that takes people only, never a role's assignees: an owner fills the role, so
ownership reached through a role could be handed on by filling it. The create door writes it for the person who makes
an undeclared role, the `owners` doors (`can_manage_owners`) give and take it, and it opens `can_manage_assignees` and
`can_read` alone.

## What the identity's delete and create judge

The mark is judged on the role as read: an assignment is a tuple, and the role's row it holds meanwhile keeps the role
from being deleted, not from being marked. The identity's `DELETE` of a marked warehouse takes no `cascade`,
`purge_bucket` or `force` (400 code 13), and of a marked project no `force`: it ends only what is empty and unprotected,
and a marked warehouse whose trash holds a dropped object refuses it 409 naming them.

Every create is judged against the row it locks (`warehouses.converge`), so one that read the warehouse before a mark
or a release changes nothing; a warehouse deleted with its bytes kept comes back as git's only with `adopt`. A delete
that keeps the bucket clears the mark on the kept row (`warehouses.mark_deleted`), so the project's admin can purge it
or bring the warehouse back. The claim's rule is one function, `registries.judge_claim`.
`services/catalog/tests/test_the_operator_declares_tenants_and_reads_no_data.py`.

## Release on removal

Release on removal. The operator releases an object at its release door when its resource is deleted under
`deletionPolicy: Retain`. While the estate declaration names no declaring identity
(`Declaration.names_declaring_identity`), nothing would ever release what that identity marked, so the tick's
`_release` clears every mark (`projects.release_marked`, `warehouses.release_marked`, `roles.release_declared`, one
transaction), keeping each object's data, records and doors. While it names no `lock_operator`, `_release_locks` clears the
mark on every lock, its places and its holders, one transaction for each project (`locks.release_declared`), audited
`lock_change` `release` on the project.

## The grant ledger

The grant ledger `sjobod.declared_grants` (`catalog.core.rows.DeclaredGrantRow`, one row per tuple and writer, keyed
by its object, relation, grantee and `source`): an estate tuple the store lacks is recorded BEFORE it is written
(`declaration.record_grant`), so a tuple never outlives its declaration unrecorded; one the store already holds is not
recorded, so a grant made at a door is never taken. A recorded tuple git no longer asks for is revoked, then its row
deleted.

With FGA off no grant is converged. Revision 0026 handed the tick's rows on tenants' objects to the declaring identity
(`source = 'identity'`), so the operator's resources own them.

## The declaring identity's grants

The declaring identity's grants (`catalog.api.declared_grants`, ADR 0235 §8): each row of the ledger names its writer
in `source`, `converge` or `identity` (revision 0025), and each reads and removes only its own; `written` (revision
0027, the catalog's only `UPDATE` on the table) says whether that writer wrote the tuple.

The grant gates (`grant_authority.authorize_grant`, `authorize_revoke`, and the members doors' `_admitted`) admit the
holder of `can_declare_grants` on the root for a project, a tenant's warehouse or a namespace in one
(`grant_authority.DECLARED_ON`; the estate's own warehouse and its names stay the catalog's), still under
`refuse_self_elevation`; the door then asks `declares_grants` again and, for that caller, records every rung it asks
for: one the store lacks, or holds only under a time box, is granted (`recorded_first`: record with `written` true,
then tuple, the record this call made dropped where the write was refused), and one the store already holds is
recorded with `written` false and left standing (`declared_grants.claimed`: unrecorded, it would be missing from
`access/declared` and the operator would ask for it on every recheck); it revokes only a tuple it wrote
(`declared_grants.wrote`), and of a rung it found drops the record and leaves the tuple (`declared_grants.let_go`), so
deleting a grant resource revokes the grant it wrote and no other.

A declaration names no uuid, so its revoke on a namespace reaches the one that stands and every one dropped under the
name that the ledger records the rung on (`access_grants._declared_on`). `declaration.forget_grants_on` removes the
identity's rows with a project's or a warehouse's row. Pinned by
`tests/integration/test_the_catalog_converges_what_git_declares.py` (the ledger rule and the tick) and
`services/catalog/tests/test_the_operator_declares_tenants_and_reads_no_data.py` (the doors, the refusals on data,
vend and raw tuples, the last administrator).

## The estate's own grants

The estate's own grants. The declaration carries `admins` (people: `auth.bootstrapAdmin`, which the chart renders
there) and `roles` (`{relation, principal}`, a machine relation of the estate root held by one of the release's
services: `lance.fgaEstateRoles`, maintenance's `reclaimer` and `reconciler`, the operator's `operator` where
`operator.enabled`, and its `lock_operator` where `operator.declaresLocks`);
`catalog.services.declaration.Declaration` refuses a machine as an admin and a person or a non-machine relation as a
role.

An admin is `admin` on the estate root (`estate:sjobod`) and `owner` of the estate's own warehouse
(`warehouse:lance_catalog`); a role is held on the root; `LANCE_FGA_MAINTAINERS` are `maintenance` on the estate's own
warehouse, which has no record for `cascade_tuples` to be written with
(`Declaration.tuples(root=..., estate_warehouse=...)`, `_Converger._wanted`). Both objects stand with no row. They go
through the same ledger, so a fresh install's grants are each audited `access_tuple_write` as `system:declaration`, a
tick as declared writes and audits nothing, and a changed `auth.bootstrapAdmin` revokes the old principal's two tuples
and grants the new one's, each audited.

Beyond the ledger, each machine role on those two objects held by one of the release's own accounts
(`LANCE_OWN_ACCOUNTS`) that git does not declare is revoked (`_Converger._revoke_undeclared_own_roles`), recorded or
not, since no door grants the release's accounts an estate role; one naming any other principal was made at a door and
stands, except the roles of `declaration.NAMED_BY_GIT` on the root, which git alone writes: each is taken from every other
holder with the alarm for a lock changed past its doors (`_revoke_undeclared_declaring_roles`). No chart hook
writes OpenFGA: only the catalog and the model hook hold a `sjobod-openfga` token.

## The tests

Pinned by `tests/integration/test_the_catalog_converges_what_git_declares.py` (the real app, a real OpenFGA, moto, the
tick run on the app's loop as its timer runs it),
`tests/chart/test_the_chart_declares_the_estate_the_catalog_converges.py` (the render: the estate's admin and roles,
and no tenant) and, live, `tests/e2e-py/test_the_estate_is_what_git_declares.py` (every tenant resource and lock Ready, its
objects `managed_by: git`, the tuples both declarations ask for held). `docs/OPERATORS.md` § 2 is the operator's
procedure.
