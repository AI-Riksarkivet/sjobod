"""What a listing answers under a permit, which starts from the few objects the permit names.

What the account or its person may see in the whole estate is never asked. A namespace above an object the permit covers is
listed once all three reach that object: the model shows a container to whoever sees something in it, so nothing more is told
than the account and the person are each told without a permit.
"""

import asyncio
from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from openfga_sdk import OpenFgaClient

from catalog.api.authz import visible_pages
from catalog.api.authz.decisions import Authorization
from catalog.api.authz.objects import listed_object, object_told_to, within
from catalog.api.dependencies import Resolver
from catalog.core.identifiers import parse_identifier
from catalog.services import table_search
from catalog.services.governed_object import GovernedObject
from catalog.services.table_search import Among, TableSearch
from lakehouse.governed import fga_ids
from lakehouse.governed.asker import Asker, PresentedPermit
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit


__all__ = ["admits", "beneath", "namespaces_now", "page_of", "shown_in", "tables_named"]


def tables_named(permit: PresentedPermit) -> frozenset[UUID]:
    """The uuid of each table the permit names."""
    return frozenset(UUID(obj.removeprefix("table:")) for obj in permit.names if obj.startswith("table:"))


async def namespaces_now(resolver: Resolver, permit: PresentedPermit) -> list[GovernedObject]:
    """Each namespace the permit names that stands. A namespace is never renamed, so one that stands has its name still."""
    named = [
        GovernedObject(kind="namespace", segments=parse_identifier(name), uuid=obj.removeprefix("namespace:"))
        for obj, name in permit.names.items()
        if obj.startswith("namespace:")
    ]

    held = await asyncio.gather(*(listed_object(resolver, "namespace", fga_ids.canonical_object_id(one.segments), segments=one.segments) for one in named))
    return [one for one, now in zip(named, held, strict=True) if now == one.fga_object()]


async def _shown(authz: Authorization, resolver: Resolver, permit: PresentedPermit) -> list[GovernedObject]:
    """What the permit names and all three may see, by the names it has now, asked once a request.

    A table whose create, register or deregister is unfinished is left out.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer, which is audited, or the database did not.
    """
    if resolver.permitted is None:
        async with (await resolver.database()).reading() as session:
            among = Among(uuids=tables_named(permit))
            found = await table_search.search_page(session, TableSearch(), after=None, limit=len(permit.names), among=among)
        tables = [GovernedObject(kind="table", segments=parse_identifier(table.name), uuid=str(table.uuid)) for table in found if table.settled]
        named = [*tables, *await namespaces_now(resolver, permit)]
        seen = await visible_pages.seen_among(authz, visible_pages.LISTING_RELATION, [one.fga_object() for one in named])
        resolver.permitted = [one for one, sees in zip(named, seen, strict=True) if sees]
    return resolver.permitted


async def admits(client: OpenFgaClient, resolver: Resolver, *, user: Asker, permit: PresentedPermit, segments: list[str]) -> bool:
    """Whether what the permit shows admits `user` to a listing of `segments`: it is that namespace, or lies beneath it.

    The root is listed to everybody. What the permit shows is asked whatever `segments` names, so the questions do not tell a
    hidden name from an absent one.

    Raises:
        ServiceUnavailableError: As in `_shown`.
    """
    shown = await _shown(Authorization(client=client, asker=user), resolver, permit)
    if not segments:
        return True
    if not any(one.segments[: len(segments)] == segments for one in shown):
        return False
    name = fga_ids.canonical_object_id(segments)
    obj = await object_told_to(user, resolver, "namespace", segments=segments)
    audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=visible_pages.LISTING_RELATION, subject=user.subject, resource=obj or f"namespace:{name}")
    return True


async def beneath(authz: Authorization | None, resolver: Resolver, segments: list[str]) -> tuple[Authorization | None, Sequence[str]]:
    """`authz`, and the objects above what lies directly in `segments` where a permit covers that namespace; else none."""
    if authz is None or authz.asker.permit is None or not segments:
        return authz, ()
    obj = await object_told_to(authz.asker, resolver, "namespace", segments=segments)
    asker = await within(resolver, authz.asker, segments, obj=obj)
    if obj is None or asker.permit is None or not asker.permit.covers(visible_pages.LISTING_RELATION, obj):
        return authz, ()
    return Authorization(client=authz.client, asker=asker), (obj,)


async def shown_in(
    authz: Authorization | None, resolver: Resolver, segments: list[str], *, kind: Literal["table", "namespace"], above: Sequence[str]
) -> list[str] | None:
    """The names directly in `segments` that lead to what the permit shows, in order.

    `None` without a permit, and where the permit covers `segments` itself (`above`, which `beneath` answered): everything in
    it is then a candidate.
    """
    if authz is None or authz.asker.permit is None or above:
        return None
    depth = len(segments)
    shown = [one for one in await _shown(authz, resolver, authz.asker.permit) if one.segments[:depth] == segments]
    if kind == "table":
        return sorted(one.segments[depth] for one in shown if one.kind == "table" and len(one.segments) == depth + 1)
    return sorted({one.segments[depth] for one in shown if len(one.segments) > depth + (one.kind == "table")})


async def page_of(
    authz: Authorization | None,
    segments: list[str],
    names: Sequence[str],
    *,
    after: str | None,
    limit: int,
    kept: visible_pages.Kept[Sequence[str]] | None = None,
) -> tuple[list[str], str | None]:
    """A page of `names`, which `shown_in` answered for `segments`, as `visible_pages.authorized_names` answers one."""

    async def itself(batch: Sequence[tuple[str, Sequence[str]]]) -> list[str | None]:
        return [name for name, _ in batch]

    candidates = visible_pages.in_hand([(name, [*segments, name]) for name in names])
    return await visible_pages.authorized_names(authz, fetch=candidates, objects_of=itself, among=frozenset(names), after=after, limit=limit, kept=kept)
