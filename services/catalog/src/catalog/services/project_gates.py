"""The locks a project expects, and the gate that keeps everybody from its rows until each of them stands.

The gate is a lock without a definition: nobody is cleared for it, manages it or is named for its upkeep. It lies on every
warehouse of the project as long as the project expects a lock, and refuses while it is shut. The project's row says what
should hold, and `catalog.api.gate_steps` writes that to OpenFGA.

Every function runs in its caller's transaction.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Final

from lance_namespace import ConcurrentModificationError, InvalidInputError, PermissionDeniedError
from openfga_sdk.client.models import ClientTuple
from sqlalchemy import Text, cast, exists, false, func, tuple_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import and_, col, not_, or_, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.not_found import ProjectNotFoundError
from catalog.core.rows import LabelDefinitionRow, LockHolderRow, LockPlaceRow
from catalog.schemas import ExpectedLocks
from catalog.services import locks, object_labels, source_edges, warehouses
from catalog.services.row_locks import waiting_at_most
from lakehouse.governed import fga_ids
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow
from lakehouse.records.project_records import ProjectRecord, ProjectRow, project_record
from lakehouse.records.table_rows import ADMITTED
from lakehouse.records.warehouse_records import WarehouseRow


#: The most locks a project may expect.
MOST_EXPECTED: Final = 20


class ProjectWaitsError(ConcurrentModificationError):
    """The project waits for the locks it expects. Nothing was ended."""

    def __init__(self, project: str) -> None:
        super().__init__(
            f"project {project!r} waits for the locks it expects, and until they stand no table of it ends: a clone that reads it would "
            "stand open. GET /management/v1/projects/{id} shows which are missing to whoever may see the project's labels"
        )
        self.project = project


class ProjectWaitsForLocksError(PermissionDeniedError):
    """A read or a write of rows is refused while the project waits for the locks it expects.

    Only for a caller who may be told of the wait; anybody else gets the plain refusal.
    """


def require_names(names: Sequence[str]) -> list[str]:
    """Answer `names` if a project may expect locks of those names.

    Raises:
        InvalidInputError: There are more than `MOST_EXPECTED`, one is there twice, or one cannot name a label.
    """
    if len(names) > MOST_EXPECTED:
        raise InvalidInputError(f"a project expects at most {MOST_EXPECTED} locks, not {len(names)}")
    if len(set(names)) < len(names):
        raise InvalidInputError("a project expects each lock once, and a name is there twice")
    return [object_labels.require_name(name) for name in names]


async def hold(session: AsyncSession, project: str) -> ProjectRecord:
    """Wait for the other changes of the project's locks and for the tables that end, and keep both waiting.

    Raises:
        ProjectNotFoundError: The project does not exist, or is being deleted.
        ConcurrentModificationError: Another transaction held the project past the wait.
    """
    async with waiting_at_most(session, what=f"project {project!r}"):
        await locks.hold_changes(session, project)
        standing = select(ProjectRow).where(col(ProjectRow.id) == project, col(ProjectRow.deleting_by).is_(None)).with_for_update()
        row = (await session.exec(standing.execution_options(populate_existing=True))).first()
    if row is None:
        raise ProjectNotFoundError(f"project not found: {project}")
    return project_record(row)


async def expect(session: AsyncSession, before: ProjectRecord, names: Sequence[str]) -> ProjectRecord:
    """Record the names of the locks the project expects. Call `hold` first, whose answer is `before`.

    A name that is added shuts the gate unless its lock stands. Only a name that is added does: a lock that the project
    expected already and that stands no longer leaves it open.

    Raises:
        ConcurrentModificationError: The gate would shut, and a table of the project is being ended, or is in a chain of clones
            too long for it to follow.
    """
    added = [name for name in names if name not in before.expects_locks]
    shuts = bool(await missing(session, before.id, added))
    if shuts and (beyond := (await source_edges.tables_out_of_reach(session, [before.id])).get(before.id)) is not None:
        raise ConcurrentModificationError(
            f"table {beyond!r} is in a chain of more than {source_edges.LONGEST_CHAIN} shallow clones, or in one that leads back to itself, "
            f"so a clone in project {before.id!r} could be read before its locks stand; end a clone of the chain first"
        )
    if shuts:
        await source_edges.refuse_while_one_ends(session, before.id)
    gate = before.gate or (uuid.uuid4() if names else None)
    values = {"expects_locks": list(names), "gate": gate, "gate_shut": before.gate_shut or shuts}
    await session.exec(update(ProjectRow).where(col(ProjectRow.id) == before.id).values(**values))
    return before.model_copy(update=values)


async def settled(session: AsyncSession, project: ProjectRecord) -> None:
    """Record that OpenFGA holds the gate open, or holds it no longer where the project expects no lock."""
    gate = project.gate if project.expects_locks else None
    await session.exec(update(ProjectRow).where(col(ProjectRow.id) == project.id).values(gate=gate, gate_shut=False))


async def missing(session: AsyncSession, project: str, names: Sequence[str]) -> list[str]:
    """Those of `names` that are no lock of the project which stands.

    A lock stands when it is defined, the project has a manager for it, and it lies settled on a namespace or a table, and on
    every namespace that git's definition names.
    """
    standing = await _standing(session, {project: names})
    return [name for name in names if (project, name) not in standing]


async def _standing(session: AsyncSession, expected: Mapping[str, Sequence[str]]) -> set[tuple[str, str]]:
    """The locks that stand of those each project expects, as the project and the name."""
    asked = [(project, name) for project, names in expected.items() for name in names]
    if not asked:
        return set()
    lies = exists().where(col(LockPlaceRow.definition) == col(LabelDefinitionRow.id), col(LockPlaceRow.state) == "locked", col(LockPlaceRow.location).is_(None))
    settled_on = select(LockPlaceRow.namespace).where(col(LockPlaceRow.definition) == col(LabelDefinitionRow.id), col(LockPlaceRow.state) == "locked")
    everywhere = col(LabelDefinitionRow.declared_places).bool_op("<@")(func.array(settled_on.scalar_subquery(), type_=ARRAY(Text)))
    its_manager = (col(LockHolderRow.project) == col(LabelDefinitionRow.project), col(LockHolderRow.role) == "manager", col(LockHolderRow.state) == "held")
    defined = (tuple_(col(LabelDefinitionRow.project), col(LabelDefinitionRow.name)).in_(asked), col(LabelDefinitionRow.locked))
    found = await session.exec(select(LabelDefinitionRow.project, LabelDefinitionRow.name).where(*defined, lies, everywhere, exists().where(*its_manager)))
    return set(found.all())


async def shown(session: AsyncSession, projects: Sequence[ProjectRecord]) -> dict[str, ExpectedLocks]:
    """What each project expects, by its id, for a caller who may see its labels."""
    standing = await _standing(session, {project.id: project.expects_locks for project in projects})
    return {
        project.id: ExpectedLocks(
            names=project.expects_locks, missing=[name for name in project.expects_locks if (project.id, name) not in standing], waits=project.gate_shut
        )
        for project in projects
    }


async def waiting(session: AsyncSession) -> list[str]:
    """The projects whose gate is shut or is being ended, by id, without those being deleted."""
    owing = or_(col(ProjectRow.gate_shut), func.cardinality(col(ProjectRow.expects_locks)) == 0)
    found = await session.exec(
        select(ProjectRow.id).where(col(ProjectRow.gate).is_not(None), col(ProjectRow.deleting_by).is_(None), owing).order_by(col(ProjectRow.id))
    )
    return list(found.all())


async def is_shut(session: AsyncSession, project: str) -> bool:
    """Whether the project's gate is shut."""
    return bool((await session.exec(select(ProjectRow.gate_shut).where(col(ProjectRow.id) == project))).first())


async def gate_of(session: AsyncSession, project: str) -> uuid.UUID | None:
    """The project's gate, or `None` where it has none."""
    row = (await session.exec(select(ProjectRow).where(col(ProjectRow.id) == project))).first()
    return row.gate if row is not None else None


async def is_a_gate(session: AsyncSession, lock: str) -> bool:
    """Whether `lock`, as OpenFGA names it, is the gate of a project."""
    # Compared as text, since a lock written past the doors may have an id that is no uuid.
    found = select(ProjectRow.id).where(cast(ProjectRow.gate, Text) == lock.partition(":")[2])
    return (await session.exec(found)).first() is not None


async def warehouses_of(session: AsyncSession, project: str) -> list[str]:
    """Every warehouse of the project that stands, those being deleted among them."""
    found = select(WarehouseRow.id).where(col(WarehouseRow.project) == project, col(WarehouseRow.deleted_at).is_(None))
    return list((await session.exec(found.order_by(col(WarehouseRow.id)))).all())


def edge(gate: uuid.UUID, warehouse: str) -> ClientTuple:
    """What lays the gate on a warehouse. It refuses nobody without `switch`."""
    return ClientTuple(user=locks.lock_object(gate), relation="lock", object=fga_ids.warehouse_object(warehouse))


def switch(gate: uuid.UUID) -> ClientTuple:
    """What shuts the gate on all its warehouses at once."""
    return ClientTuple(user=fga_ids.USER_WILDCARD, relation="everyone", object=locks.lock_object(gate))


def laid_on(project: ProjectRecord, warehouse: str) -> list[ClientTuple]:
    """What lays the project's gate on a new warehouse, and shuts it where it is shut. Empty for a project without a gate."""
    if project.gate is None:
        return []
    return [edge(project.gate, warehouse), *([switch(project.gate)] if project.gate_shut else [])]


#: The name of a table, or the last one of a table in the trash.
_NAME: Final = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))


async def begin_an_end(session: AsyncSession, table_uuid: str, *, warehouse: str) -> None:
    """Keep every gate and lock of the project out until the transaction ends, before a table's relations go ahead of its row.

    The caller records `REVOKING` on the row in the same transaction, which keeps them out from then on
    (`source_edges.refuse_while_one_ends`).

    Raises:
        ProjectWaitsError: The project waits for its locks.
    """
    if (project := await warehouses.project_of(session, warehouse)) is not None:
        await locks.hold_changes(session, project)
    await refuse_an_end(session, table_uuid)


async def refuse_an_end(session: AsyncSession, table_uuid: str) -> None:
    """Refuse the end of a table while its project's gate is shut, and keep the gate from shutting until the transaction ends.

    A clone in another project is under the gate only through the table it reads. A table whose create is undone may end, and
    one whose registration is undone before it was admitted, since no clone of it was let through.

    Raises:
        ProjectWaitsError: The project waits for its locks.
    """
    step = func.coalesce(col(GovernedObjectRow.owed_step), "")
    admitted = func.coalesce(col(GovernedObjectRow.owed_detail).contains({ADMITTED: True}), false())
    unfinished = or_(step == "create", and_(step == "register", not_(admitted)))
    held = (
        select(ProjectRow.id, ProjectRow.gate_shut)
        .join(WarehouseRow, col(WarehouseRow.project) == col(ProjectRow.id))
        .join(GovernedObjectRow, func.split_part(_NAME, CATALOG_DELIMITER, 1) == col(WarehouseRow.id))
        .where(col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid), col(GovernedObjectRow.kind) == "table", not_(unfinished))
    )
    found = (await session.exec(held.with_for_update(read=True, of=ProjectRow))).first()
    if found is not None and found[1]:
        raise ProjectWaitsError(found[0])


async def refuse_to_end_above(session: AsyncSession, container: Sequence[str]) -> None:
    """Refuse the end of a warehouse or a namespace while its project's gate is shut and a table beneath it has a row.

    The gate reaches such a table, in the trash or not, over the relations of everything above it.

    Raises:
        ProjectWaitsError: The project waits for its locks.
    """
    waits = select(ProjectRow.id).join(WarehouseRow, col(WarehouseRow.project) == col(ProjectRow.id))
    project = (await session.exec(waits.where(col(WarehouseRow.id) == container[0], col(ProjectRow.gate_shut)))).first()
    if project is None:
        return
    beneath = fga_ids.canonical_object_id(list(container)) + CATALOG_DELIMITER
    a_table = select(GovernedObjectRow.object_uuid).where(col(GovernedObjectRow.kind) == "table", func.starts_with(_NAME, beneath))
    if (await session.exec(a_table.limit(1))).first() is not None:
        raise ProjectWaitsError(project)
