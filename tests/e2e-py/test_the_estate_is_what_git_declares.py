"""Every tenant and grant declared in git stands on the deployed estate.

The Sjöbod operator makes the tenants from the resources in the release's namespace (`deploy/tenants/`), and the catalog
itself makes the estate's own grants from the ConfigMap `<release>-catalog-declaration`. The test only reads.
"""

import json
from datetime import UTC, datetime

import pytest
from byo_scenario import ADMIN_USER, CATALOG, DEX, Identity, ok
from chaos import RELEASE, kubectl
from pydantic import AwareDatetime, BaseModel, ConfigDict
from scratch_tenant import tuples_on

from catalog.services.declaration import Declaration, GrantTuple
from lakehouse.governed.fga_ids import user_object


#: The same on every estate (`lakehouse.governed.settings.FgaSettings`).
ESTATE_ROOT, ESTATE_WAREHOUSE = "estate:sjobod", "warehouse:lance_catalog"

#: The kinds the operator reconciles, as `kubectl get` names them.
KINDS = ("lakehouseprojects", "lakehousewarehouses", "lakehousegrants", "lakehouseroles", "lakehouselocks")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not (CATALOG and DEX), reason="set LANCE_E2E_CATALOG_URL and LANCE_E2E_DEX (a deployed estate)"),
]


class _Read(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class Condition(_Read):
    type: str
    status: str


class PlaceStatus(_Read):
    namespace: str
    exists: bool | None = None


class Status(_Read):
    conditions: list[Condition] = []
    id: str = ""
    places: list[PlaceStatus] = []

    @property
    def unmade(self) -> set[str]:
        return {place.namespace for place in self.places if place.exists is False}


class Meta(_Read):
    name: str


class Ref(_Read):
    name: str


class Maintained(_Read):
    retentionDays: int | None = None  # noqa: N815 — the resource's own field name
    cleanupEnabled: bool  # noqa: N815 — the resource's own field name


class ProjectSpec(_Read):
    id: str
    admins: list[str] = []
    maintenancePolicy: Maintained | None = None  # noqa: N815 — the resource's own field name


class WarehouseSpec(_Read):
    id: str
    managedAccess: bool = False  # noqa: N815 — the resource's own field name


class RoleSpec(_Read):
    members: list[str] = []


class GrantTarget(_Read):
    projectRef: Ref | None = None  # noqa: N815 — the resource's own field name
    warehouseRef: Ref | None = None  # noqa: N815 — the resource's own field name


class GrantSpec(_Read):
    target: GrantTarget
    relation: str
    principal: str = ""
    roleRef: Ref | None = None  # noqa: N815 — the resource's own field name


class CatalogProject(_Read):
    id: str


class Place(_Read):
    warehouse: str
    path: list[str]

    @property
    def name(self) -> str:
        return "$".join([self.warehouse, *self.path])


class Clearance(_Read):
    principal: str
    until: AwareDatetime | None = None


class LockSpec(_Read):
    projectRef: CatalogProject  # noqa: N815 — the resource's own field name
    name: str
    managers: list[str]
    places: list[Place]
    cleared: list[Clearance] = []
    upkeep: list[str] = []

    def holders(self, uuid: str) -> set[GrantTuple]:
        """Each tuple the lock asks for where its definition has `uuid`. A clearance whose time is up asks for none."""
        cleared = [one.principal for one in self.cleared if one.until is None or one.until > datetime.now(UTC)]
        named = [
            (f"project:{self.projectRef.id}", "lock_manager", self.managers),
            (f"lock:{uuid}", "cleared", cleared),
            (f"lock:{uuid}", "upkeep", self.upkeep),
        ]
        return {GrantTuple(user=user_object(one), relation=relation, object=obj) for obj, relation, principals in named for one in principals}


class Definition(_Read):
    uuid: str
    name: str
    locked: bool
    managed_by: str | None = None


class Resource[S: _Read](_Read):
    kind: str
    metadata: Meta
    spec: S
    status: Status = Status()

    @property
    def ready(self) -> bool:
        return any(c.type == "Ready" and c.status == "True" for c in self.status.conditions)


class Tenants(BaseModel):
    """The tenant resources in the release's namespace, and the locks in every namespace, since they may have one of their own."""

    projects: list[Resource[ProjectSpec]]
    warehouses: list[Resource[WarehouseSpec]]
    roles: list[Resource[RoleSpec]]
    grants: list[Resource[GrantSpec]]
    locks: list[Resource[LockSpec]]
    not_ready: list[str]

    def tuples(self) -> set[GrantTuple]:
        """Each tuple the resources ask for. A role's id is the one its resource's status reports."""
        project_ids = {p.metadata.name: p.spec.id for p in self.projects}
        warehouse_ids = {w.metadata.name: w.spec.id for w in self.warehouses}
        role_ids = {r.metadata.name: r.status.id for r in self.roles}
        wanted = {GrantTuple(user=user_object(admin), relation="admin", object=f"project:{p.spec.id}") for p in self.projects for admin in p.spec.admins}
        wanted |= {GrantTuple(user=user_object(member), relation="assignee", object=f"role:{r.status.id}") for r in self.roles for member in r.spec.members}
        for grant in self.grants:
            target = grant.spec.target
            if grant.spec.roleRef is not None:
                user = f"role:{role_ids[grant.spec.roleRef.name]}#assignee"
            else:
                user = user_object(grant.spec.principal)
            if target.projectRef is not None:
                obj = f"project:{project_ids[target.projectRef.name]}"
            else:
                assert target.warehouseRef is not None, f"{grant.metadata.name} targets a namespace, which this module does not read"
                obj = f"warehouse:{warehouse_ids[target.warehouseRef.name]}"
            wanted.add(GrantTuple(user=user, relation=grant.spec.relation, object=obj))
        return wanted


@pytest.fixture(scope="module")
def tenants() -> Tenants:
    read = {kind: json.loads(kubectl("get", kind, "-o", "json", *(["-A"] if kind == "lakehouselocks" else [])))["items"] for kind in KINDS}
    every = [Resource[_Read].model_validate(item) for items in read.values() for item in items]
    return Tenants(
        projects=[Resource[ProjectSpec].model_validate(item) for item in read["lakehouseprojects"]],
        warehouses=[Resource[WarehouseSpec].model_validate(item) for item in read["lakehousewarehouses"]],
        roles=[Resource[RoleSpec].model_validate(item) for item in read["lakehouseroles"]],
        grants=[Resource[GrantSpec].model_validate(item) for item in read["lakehousegrants"]],
        locks=[Resource[LockSpec].model_validate(item) for item in read["lakehouselocks"]],
        not_ready=sorted(f"{r.kind}/{r.metadata.name}" for r in every if not r.ready),
    )


@pytest.fixture(scope="module")
def declaration() -> Declaration:
    """The estate's own grants, parsed with the catalog's model."""
    rendered = json.loads(kubectl("get", f"configmap/{RELEASE}-catalog-declaration", "-o", "json"))
    return Declaration.model_validate_json(rendered["data"]["declaration.json"])


@pytest.fixture(scope="module")
def admin() -> Identity:
    """The estate admin, who reads every project, warehouse and tuple."""
    return Identity.person(ADMIN_USER)


def _definition(admin: Identity, lock: LockSpec) -> Definition:
    """The lock as its project lists it. The lock itself is shown to its managers alone."""
    defined = ok(admin.http.get(f"{CATALOG}/management/v1/projects/{lock.projectRef.id}/labels", timeout=60))
    [definition] = [one for one in map(Definition.model_validate, defined) if one.name == lock.name]
    return definition


def _lies_on(admin: Identity, lock: LockSpec, namespace: str) -> bool:
    carried = ok(admin.http.post(f"{CATALOG}/management/v1/namespace/{namespace}/labels/describe", timeout=60))
    return (lock.projectRef.id, lock.name, "own", "locked") in [(one["project"], one["name"], one["lies"], one["state"]) for one in carried["locks"]]


def test_every_declared_tenant_is_ready_and_stands_managed_by_git_with_its_grants(tenants: Tenants, declaration: Declaration, admin: Identity) -> None:
    assert tenants.projects and tenants.warehouses, f"the release {RELEASE}'s namespace declares no project or no warehouse, so nothing here is read"
    projects = {p.spec.id: ok(admin.http.get(f"{CATALOG}/management/v1/projects/{p.spec.id}", timeout=60)).get("managed_by") for p in tenants.projects}
    warehouses = {w.spec.id: ok(admin.http.get(f"{CATALOG}/management/v1/warehouses/{w.spec.id}", timeout=60)).get("managed_by") for w in tenants.warehouses}
    locks = [(lock.spec, _definition(admin, lock.spec)) for lock in tenants.locks]
    wanted = tenants.tuples() | declaration.tuples(root=ESTATE_ROOT, estate_warehouse=ESTATE_WAREHOUSE)
    wanted |= {one for lock, defined in locks for one in lock.holders(defined.uuid)}
    held = {obj: tuples_on(admin, obj) for obj in sorted({grant.object for grant in wanted})}
    missing = sorted(f"{grant.user} {grant.relation} {grant.object}" for grant in wanted if (grant.user, grant.relation) not in held[grant.object])
    policies = {p.spec.id: ok(admin.http.post(f"{CATALOG}/management/v1/project/{p.spec.id}/policy/describe", timeout=60)) for p in tenants.projects}
    managed = {w.spec.id: ok(admin.http.post(f"{CATALOG}/management/v1/warehouse/{w.spec.id}/managed-access/describe", timeout=60)) for w in tenants.warehouses}

    assert (tenants.not_ready, projects, warehouses, missing) == (
        [],
        dict.fromkeys((p.spec.id for p in tenants.projects), "git"),
        dict.fromkeys((w.spec.id for w in tenants.warehouses), "git"),
        [],
    )
    assert {project: (kept.get("retention_days"), kept["cleanup_enabled"]) if kept["set"] else None for project, kept in policies.items()} == {
        p.spec.id: (p.spec.maintenancePolicy.retentionDays, p.spec.maintenancePolicy.cleanupEnabled) if p.spec.maintenancePolicy else None
        for p in tenants.projects
    }
    assert {warehouse: kept["managed_access"] for warehouse, kept in managed.items()} == {w.spec.id: w.spec.managedAccess for w in tenants.warehouses}
    assert [defined for _, defined in locks if not defined.locked or defined.managed_by != "git"] == []
    # A namespace that nobody has made yet carries nothing, and is locked once it is made.
    made = [(lock.spec, place.name) for lock in tenants.locks for place in lock.spec.places if place.name not in lock.status.unmade]
    assert [(lock.name, namespace) for lock, namespace in made if not _lies_on(admin, lock, namespace)] == []
