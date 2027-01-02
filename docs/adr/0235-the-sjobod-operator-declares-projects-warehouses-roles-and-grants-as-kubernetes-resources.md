# 0235. The Sjöbod operator declares projects, warehouses, roles and grants as Kubernetes resources (2026-12-07)

**Status:** accepted, built in `operator/`. Supersedes the tenant part of
[ADR 0206](0206-the-tenant-stays-above-the-warehouse-names-belong-to-the-warehouse-and-the-catalog-converges-what-git-declares.md)
(tenants declared in the chart's values and converged by the catalog); its tenant shape and its naming rule stand.

## Context

Tenants declared in the chart's values have no status per object, make every tenant a change to the lakehouse's own values, and
cannot declare a grant on a namespace or to a person.

## Decision

1. **Four namespaced resources in the API group `sjobod.dev`**, version `v1alpha1`: `LakehouseProject`, `LakehouseWarehouse`,
   `LakehouseRole` (a project's role and its members) and `LakehouseGrant`. The group names the product and no organisation. A Go
   operator in `operator/` reconciles them, shipped as its own image and Helm release, with its resource definitions in a chart of
   their own. A later stable version is served beside `v1alpha1` with a conversion.
2. **Only through the catalog's API.** The operator calls the catalog's own doors with its pod's projected token, and holds no Secret
   access and no store, bus or OpenFGA credential. The catalog stays the record; deleting the operator loses nothing.
3. **The estate's own grants stay the catalog's.** The chart keeps an `estate` section (the first admin, the release's own service
   roles, and the operator's role), which the catalog converges. The operator cannot grant itself authority.
4. **The operator's authority is one narrow role on the estate root**: it creates and changes projects, warehouses and roles, and
   grants on them and on namespaces. It holds no data rung and is vended no credential.
5. **A resource refers only to resources in its own Kubernetes namespace, and each watched namespace declares only the ids it is
   listed for.** The operator is one identity at the catalog for every namespace it watches, so being watched is a position, and
   zero trust admits nothing by position.
   - The operator chart's `watchNamespaces` maps a namespace to the project and warehouse ids its resources may declare, each an exact
     id or a prefix ending in `*`. The release's own namespace may declare any id unless it is listed.
   - A resource naming an id outside its namespace's list, or an id another resource holds, reports `Conflict`, and no catalog door is
     called for it.
   - A role or a grant is confined through the project or warehouse it references, and the list is read again at each reconcile.
   - A resource whose id left its namespace's list changes nothing more, and a deleted one goes without releasing, deleting or
     revoking anything: its finalizer and its status are no evidence, since whoever writes in that namespace may have set them by
     hand. What it declared stays as it is and stays git's, until a namespace that is listed for it declares it again.
6. **An object that already exists is adopted only on request** (`adopt: true`). Otherwise the resource reports `Conflict` and changes
   nothing.
7. **A declared object is `managed_by: git`**, and its doors refuse a change to what git declares of it.
8. **Grants reach projects, warehouses and namespaces, to machines and to people.** A grant on a namespace that does not exist reports
   `Waiting` and applies when it does. Deleting a grant resource revokes the grant it wrote and no other. Tables are not declared.
9. **Deleting a project or warehouse resource keeps the object and its data** (`deletionPolicy: Retain`, the default) and releases it
   to its doors. `Delete` is an explicit choice per resource and calls the catalog's delete without `force`, so it never removes a
   protected or non-empty object.
10. **Drift is corrected on a timer and reported first**: each resource carries `Ready` and `Drifted` conditions, the difference found,
    and the generation it acted on. `CatalogAnswered` says whether the catalog answered when it was last asked, and `Ready` keeps
    what it answered before, so an outage of the catalog stops nothing that waits for a resource. A failed reconcile is tried again
    after a wait that never exceeds the timer's.
11. **The operator is optional and ships no tenant.** Without it the lakehouse serves its API as before, and the catalog starts empty.
12. **A warehouse declares its managed access and a project its maintenance policy**, through the catalog's own doors, which then
    admit the declaring identity alone. A field left out means off, and no policy of the project's own. The policy is set before the
    project is `Ready`, so no table is made ungoverned.
13. **A resource that is not well is seen from outside the cluster's API**: the operator exports a gauge of its resources by kind and
    readiness, the lakehouse's alert rules hold one on it, and `deploy/argocd/lakehouse-health.yaml` is the health check the platform
    loads into Argo CD.
14. **The operator holds no right across the cluster**, so a namespace deleted before its tenant resources takes the operator's Role
    with it and waits for an administrator. `docs/OPERATORS.md` § 2 holds the order that avoids it and the way out.

**Extended by ADR 0245: a fifth resource, `LakehouseLock`, and `expectsLocks` on `LakehouseProject`.**

15. **A lock is declared from a namespace listed for it.** Whoever may write a `LakehouseLock` can let themselves in, so the operator
    chart's `lockNamespaces` lists those namespaces apart from `watchNamespaces`, is empty by default, and holds for the release's own
    namespace too. The operator declares a lock under an estate role of its own, `lock_operator`, which the lakehouse chart gives it
    only with `operator.declaresLocks: true`.
16. **A lock names its project by id**, because its resource stands in another namespace than the project's. It has no `deletionPolicy`:
    deleting the resource hands the lock to its managers and unlocks nothing.
17. **Each lock resource records the managers it appointed.** Managers belong to the project, which has those of all its lock resources
    together. One is removed by a resource that appointed them, once no resource names them, so a resource that the operator cannot
    read costs nobody their place.
18. **A name leaves `expectsLocks` only from a namespace that `lockNamespaces` lists for the project.** It opens rows, and the right to
    do it is the operator's and not the author's. Adding one only shuts, so every namespace that may declare the project can. A name
    that may not go stays, the rest of the project is made, and the resource is not `Ready`.
19. **A refused account leaves no place of a lock open.** The catalog's refusal of a manager, a clearance or an upkeep account is
    reported once the places are laid, and no old place is lifted while one stands.
20. **A lock resource outside `lockNamespaces` changes nothing**, and a deleted one goes without releasing its lock. Its finalizer and
    its status are no evidence, since whoever writes in that namespace may have set them by hand. The lock stays git's until a listed
    namespace declares it, or `operator.declaresLocks` is turned off.
21. **The definition of a lock names all its places**, and is sent before any is laid. A project that expects the lock opens only once
    it lies on each of them, also where the warehouse of one lands later.

## Consequences

- Go is a third product plane, with its own gates in `make check` and the Dagger lanes.
- A mistaken delete or an Argo CD prune never removes a warehouse of tables.

## Alternatives considered

Read from an operator that installs a catalog server, a Terraform provider and two operators for other catalogs:

- **A stored admin secret, or a first caller who takes the server over:** the operator presents a short-lived pod token and a role
  declared in git.
- **Ownership recorded only on the declaring side:** a change made by hand would stand until the next reconcile. Sjöbod's doors refuse
  it.
- **Deleting data when a declaration is removed:** a mistaken delete would take the tables with it.
