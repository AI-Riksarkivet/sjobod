"""Resolves a name to the OpenFGA object that holds its grants: `table:<uuid>` or `namespace:<uuid>`.

A name is resolved once per request (`catalog.api.dependencies.Resolver`), so a request acts on the object it was
authorized on even when the name is given to another object meanwhile.
"""

import asyncio
import logging
from collections.abc import Collection, Mapping, Sequence
from typing import Literal

from fastapi.concurrency import run_in_threadpool
from lance_namespace import LanceNamespace, NamespaceNotFoundError, TableNotFoundError

from catalog.api.authz.rungs import TRASH_DOORS
from catalog.api.dependencies import Resolver
from catalog.core import waves, write_judge
from catalog.services import object_uuids, table_claims, table_rows
from catalog.services.governed_object import Descendants, GovernedObject, UnidentifiedTable
from lakehouse.database import Database
from lakehouse.governed import fga_ids
from lakehouse.governed.asker import Asker
from lakehouse.governed.settings import FgaSettings
from lakehouse.records import trash
from lakehouse.records.trash import TrashKind


__all__ = [
    "GovernedObject",
    "identify_descendants",
    "identify_namespace",
    "listed_namespaces",
    "listed_object",
    "listed_tables",
    "named_object",
    "namespace_parent",
    "object_told_to",
    "owned_object",
    "parent_now",
    "parent_object_of",
    "resolve_rung",
    "rung_label",
    "rung_on",
    "standing",
    "standing_ancestors",
    "staying_among",
    "trashed_among",
    "trashed_at_or_above",
    "within",
]


log = logging.getLogger(__name__)


def _named(fga_type: str, segments: Sequence[str], *, in_trash: bool = False) -> write_judge.Named | None:
    """`segments` as a name to resolve to a uuid, or `None` for a type that is not identified by one."""
    if fga_type == "table":
        return write_judge.Named(kind="table", segments=tuple(segments), in_trash=in_trash)
    if fga_type == "namespace":
        return write_judge.Named(kind="namespace", segments=tuple(segments), in_trash=in_trash)
    return None


def rung_on(relation: str, fga_type: str, segments: Sequence[str], *, suffix: str = "") -> write_judge.Rung:
    """The question of `relation` on the object `segments` names.

    On a route in `TRASH_DOORS`, the name may also resolve to an object in the trash.
    """
    named = _named(fga_type, segments, in_trash=suffix in TRASH_DOORS)
    return write_judge.Rung(relation=relation, on=named if named is not None else fga_ids.addressed_object(fga_type, list(segments)))


def rung_label(rung: write_judge.Rung) -> str:
    """The object `rung` asks about, by name, for a refusal or an audit record.

    The label is the same whether or not the object exists, so a refusal does not reveal which names exist.
    """
    if isinstance(rung.on, str):
        return rung.on
    return fga_ids.addressed_object(rung.on.kind, list(rung.on.segments))


async def object_told_to(user: Asker, resolver: Resolver, kind: str, *, segments: list[str]) -> str | None:
    """The OpenFGA object of a table or namespace, or `None` when nothing has the name.

    Under a permit it is `None` for an object that no uuid identifies too. No permit covers one, and its own refusal would
    tell the caller that it exists.

    Raises:
        UnidentifiedObjectError: The object has no uuid, and `user` acts under no permit.
    """
    try:
        return await resolver.object(kind, segments)
    except object_uuids.UnidentifiedObjectError:
        if user.permit is None:
            raise
        return None


async def resolve_rung(resolver: Resolver, rung: write_judge.Rung, *, user: Asker) -> str | None:
    """The OpenFGA object `rung` asks about, or `None` when nothing has its name, as `object_told_to` tells `user`.

    On a trash route, a name with no live object resolves to the trashed one, and to `None` when the trash holds several.
    """
    if isinstance(rung.on, str):
        return rung.on
    obj = await object_told_to(user, resolver, rung.on.kind, segments=list(rung.on.segments))
    if obj is None and rung.on.in_trash:
        trashed = await resolver.trashed(rung.on.kind, list(rung.on.segments))
        if len(trashed) == 1:
            return fga_ids.object_of(rung.on.kind, trashed[0].uuid)
    return obj


async def standing_ancestors(resolver: Resolver, segments: list[str], *, user: Asker) -> list[str]:
    """The OpenFGA object of every ancestor namespace of `segments` that exists, as `object_told_to` tells `user`."""
    above = [await object_told_to(user, resolver, "namespace", segments=segments[:depth]) for depth in range(1, len(segments))]
    return [ancestor for ancestor in above if ancestor is not None]


async def within(resolver: Resolver, user: Asker, segments: list[str], *, obj: str | None) -> Asker:
    """`user`, its permit also covering `obj`, what `segments` names, where it covers a namespace above it.

    Skipping this only narrows the permit: what is beneath a permitted namespace is then not covered.
    """
    if user.permit is None:
        return user
    chain = [*await standing_ancestors(resolver, segments, user=user), *([] if obj is None else [obj])]
    return user.model_copy(update={"permit": user.permit.reaching(chain)})


async def trashed_at_or_above(resolver: Resolver, fga_type: str, segments: list[str]) -> list[str]:
    """The objects the trash holds under `segments` or an ancestor's name, whatever has those names now.

    An answer that depended on what exists there now would tell the caller about a namespace it cannot see.
    """
    objects: list[str] = []
    for depth in range(1, len(segments) + 1):
        if depth == len(segments) and fga_type not in ("table", "namespace"):
            continue  # the trash holds only tables and namespaces
        kind: TrashKind = "namespace" if depth < len(segments) or fga_type == "namespace" else "table"
        trashed = {record.uuid for record in await resolver.trashed(kind, segments[:depth])}
        objects += [fga_ids.object_of(kind, uuid) for uuid in sorted(trashed)]
    return objects


async def named_object(resolver: Resolver, fga_type: str, segments: list[str]) -> tuple[str, str | None]:
    """The OpenFGA object an endpoint's path names, and its name: `table:<uuid>` and the table's name, for one.

    A classification label, a warehouse and a project are their own ids, and answer no name.

    Raises:
        TableNotFoundError: No table has the name.
        NamespaceNotFoundError: No namespace has the name.
    """
    canonical = fga_ids.canonical_object_id(segments)
    if fga_type not in ("table", "namespace"):
        return f"{fga_type}:{canonical}", None
    obj = await resolver.object(fga_type, segments)
    if obj is None:
        raise (TableNotFoundError if fga_type == "table" else NamespaceNotFoundError)(f"{fga_type} not found: {canonical}")
    return obj, canonical


async def listed_object(resolver: Resolver, kind: Literal["table", "namespace"], name: str, *, segments: list[str]) -> str | None:
    """The OpenFGA object a listed `name` resolves to, or `None` when it names nothing or has no uuid, which is logged."""
    try:
        return await resolver.object(kind, segments)
    except object_uuids.UnidentifiedObjectError as unidentified:
        log.error("listing_left_out_unidentified_object", extra={"kind": kind, "object_name": name, "location": unidentified.location})
        return None


async def listed_tables(resolver: Resolver, named: Sequence[tuple[str, Sequence[str]]]) -> list[str | None]:
    """`listed_object` for a batch of tables, each the name it is listed under and its segments.

    The settled names are read in one statement, and any other by itself.
    """
    await resolver.read_settled_tables([segments for _, segments in named])
    return list(await asyncio.gather(*(listed_object(resolver, "table", listed, segments=list(segments)) for listed, segments in named)))


async def listed_namespaces(resolver: Resolver, uuids: Mapping[str, str], named: Sequence[tuple[str, Sequence[str]]]) -> list[str | None]:
    """`listed_object` for a batch of namespaces inside a warehouse, from the uuids the warehouse's index records by name.

    A name `uuids` lacks is resolved by itself: the namespace is gone by now, or carries no uuid.
    """

    async def judged_on(listed: str, segments: Sequence[str]) -> str | None:
        if (uuid := uuids.get(fga_ids.canonical_object_id(list(segments)))) is not None:
            return fga_ids.namespace_object(uuid)
        return await listed_object(resolver, "namespace", listed, segments=list(segments))

    return list(await asyncio.gather(*(judged_on(listed, segments) for listed, segments in named)))


async def identify_namespace(resolver: Resolver, ns: LanceNamespace, segments: list[str]) -> GovernedObject:
    """The namespace `segments` names, as this request first resolved it, which is the one it was authorized on.

    Before changing the namespace by name, call `require_namespace_as_identified`: the name may hold another by then.

    Raises:
        NamespaceNotFoundError: No such namespace.
        UnidentifiedNamespaceError: The namespace has no uuid.
    """
    uuid = await resolver.namespace_uuid(segments, ns=ns)
    if uuid is None:
        raise NamespaceNotFoundError(f"namespace not found: {fga_ids.canonical_object_id(segments)}")
    return GovernedObject(kind="namespace", segments=segments, uuid=uuid)


async def standing(ns: LanceNamespace, database: Database, kind: Literal["table", "namespace"], *, segments: list[str]) -> GovernedObject:
    """The object `segments` names now, read afresh.

    This may not be the object the request was authorized on. For that one, use `identify_namespace` or
    `ResolvedTableDep`.

    Raises:
        TableNotFoundError: No such table.
        NamespaceNotFoundError: No such namespace.
        UnidentifiedObjectError: The object has no uuid.
    """
    if kind == "table":
        resolved = await run_in_threadpool(table_claims.resolve, ns, database, segments)
        return GovernedObject(kind=kind, segments=segments, uuid=resolved.require_uuid(), location=resolved.location or "")
    return GovernedObject(kind=kind, segments=segments, uuid=await run_in_threadpool(object_uuids.require_namespace_uuid, ns, segments))


async def identify_descendants(ns: LanceNamespace, database: Database, descendants: list[tuple[str, list[str]]]) -> Descendants:
    """Every descendant a cascade is about to remove, in the order given, with tables that have no uuid listed apart.

    Raises:
        UnidentifiedNamespaceError: A namespace has no uuid.
    """
    found = await waves.in_waves(descendants, lambda child: _listed(ns, database, resource=child[0], segments=child[1]))
    return Descendants(
        identified=[item for item in found if isinstance(item, GovernedObject)],
        unidentified=[item for item in found if isinstance(item, UnidentifiedTable)],
    )


async def _listed(ns: LanceNamespace, database: Database, *, resource: str, segments: list[str]) -> GovernedObject | UnidentifiedTable:
    """One descendant with its uuid, or as a table whose location no row holds."""
    try:
        return await standing(ns, database, "table" if resource == "table" else "namespace", segments=segments)
    except object_uuids.UnidentifiedTableError as unidentified:
        if unidentified.location is None:
            raise
        return UnidentifiedTable(segments=segments, location=unidentified.location)


def owned_object(resource: str, uuid: str) -> str:
    """The OpenFGA object a new `resource`'s first grants are written on."""
    return fga_ids.object_of("table" if resource == "table" else "namespace", uuid)


async def parent_object_of(resolver: Resolver, settings: FgaSettings, resource: str, *, segments: list[str]) -> str | None:
    """The object a new child's `parent` edge names: its warehouse directly under one, else the namespace above it.

    No route creates a name of one segment. Its parent is the default warehouse for a namespace and `None` for a table,
    whose `parent` relation takes only a namespace.

    Raises:
        NamespaceNotFoundError: The parent namespace is gone.
    """
    if len(segments) > 1:
        parent = await resolver.object("namespace", segments[:-1])
        if parent is None:
            raise NamespaceNotFoundError(f"namespace not found: {fga_ids.canonical_object_id(segments[:-1])}")
        return parent
    return settings.fga_default_warehouse_object if resource == "namespace" else None


async def parent_now(resolver: Resolver, settings: FgaSettings, segments: list[str]) -> str | None:
    """The object the parent of namespace `segments` resolves to, or `None` when nothing has the parent's name.

    A namespace of one segment has the default warehouse as its parent.
    """
    if len(segments) > 1:
        return await resolver.object("namespace", segments[:-1])
    return settings.fga_default_warehouse_object


async def namespace_parent(resolver: Resolver, settings: FgaSettings, segments: list[str]) -> str:
    """`parent_object_of` for a namespace, which always has a parent.

    Raises:
        NamespaceNotFoundError: The parent namespace is gone.
    """
    parent = await parent_object_of(resolver, settings, "namespace", segments=segments)
    if parent is None:
        raise NamespaceNotFoundError(f"namespace not found: {fga_ids.canonical_object_id(segments[:-1])}")
    return parent


async def trashed_among(database: Database, objects: Collection[str]) -> set[str]:
    """Which of the OpenFGA `objects` the trash holds, whose grants and records must stay.

    An undrop needs them, and so does the purge of a destroyed table's bytes.

    Raises:
        ServiceUnavailableError: The catalog's database did not answer.
    """
    uuids = {obj.partition(":")[2]: obj for obj in objects if obj.startswith(("table:", "namespace:"))}
    async with database.reading() as session:
        return {uuids[kept] for kept in await trash.kept_among(session, uuids)}


async def staying_among(database: Database, objects: Collection[str]) -> set[str]:
    """Which of the OpenFGA `objects` a removal of their namespace leaves alone when only a `child` edge names them.

    Those are the objects in the trash, and each table with a row, unless the row owes the table's own removal.

    Raises:
        ServiceUnavailableError: The catalog's database did not answer.
    """
    uuids = {obj.partition(":")[2]: obj for obj in objects if obj.startswith(("table:", "namespace:"))}
    async with database.reading() as session:
        return {uuids[staying] for staying in await table_rows.staying_among(session, uuids)}
