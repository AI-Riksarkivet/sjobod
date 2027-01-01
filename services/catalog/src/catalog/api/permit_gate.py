"""Holds a request of a machine account to a permit, before its body is read and whatever the account was granted.

The estate's declaration names the accounts that act only under a permit (`Declaration.permit_only`). It is read at each
request of a machine account, in every pod, so a change holds at the next request once the kubelet has refreshed the mounted
file. An account it does not name may present a permit too, and is then held to it.

A request presents a permit by its id, in one header. The id proves nothing: the account's own token does, and a permit
counts only for the account it names.
"""

import logging
from typing import Annotated, Final
from uuid import UUID

from fastapi import Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from lance_namespace import InvalidInputError, PermissionDeniedError, ServiceUnavailableError, UnsupportedOperationError

from catalog.api.audited_route import door_of, name_the_door
from catalog.api.dependencies import get_database
from catalog.api.permit_standing import read_standing
from catalog.core.config import Settings
from catalog.services import declaration
from lakehouse.governed import fga_ids
from lakehouse.governed.admission import Caller, admit_under
from lakehouse.governed.asker import PresentedPermit
from lakehouse.governed.audit import ActingUnder, AuditAction, AuditOutcome, acting_under, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.governed.idp_identity import PersonPrincipal
from lakehouse.governed.machine_identity import ServicePrincipal


__all__ = ["OPEN_DOORS", "document_the_header", "judge_the_account", "name_the_permit", "require_still_standing"]

log = logging.getLogger(__name__)

_HEADER: Final = "x-lance-permit"

#: The doors that take a request under a permit, by method and path template. Every other door refuses one. A door may be
#: listed once everything it answers is asked under the permit, and it declares `document_the_header`. One that writes must also
#: name the person and the permit in every record of the write, the ones the catalog makes later included.
OPEN_DOORS: Final = frozenset(
    {
        "GET /v1/namespace/{id}/list",
        "GET /v1/namespace/{id}/table/list",
        "GET /v1/table",
        "POST /management/v1/namespace/{id}/access/my-permissions",
        "POST /management/v1/table/{id}/access/my-permissions",
        "POST /v1/namespace/{id}/describe",
        "POST /v1/namespace/{id}/exists",
        "POST /v1/table/{id}/analyze_plan",
        "POST /v1/table/{id}/count_rows",
        "POST /v1/table/{id}/describe",
        "POST /v1/table/{id}/exists",
        "POST /v1/table/{id}/explain_plan",
        "POST /v1/table/{id}/insert",
        "POST /v1/table/{id}/merge_insert",
        "POST /v1/table/{id}/query",
        "POST /v1/table/{id}/version/describe",
        "POST /v1/table/{id}/version/list",
    }
)

# One sentence each for every door, so a refusal tells nothing of what the request named.
_WITHOUT_ONE: Final = "this account acts only under a permit, and this request presents none that stands for it"
_CLOSED: Final = "this door takes no request that presents a permit"


async def document_the_header(
    permit: Annotated[
        str | None,
        Header(
            alias=_HEADER,
            description=(
                "The id of the permit a machine account acts under. The request is then answered as far as the permit, the account's own grants "
                "and the grants of the person who gave the permit all reach."
            ),
        ),
    ] = None,
) -> None:
    """Name the header in the published document of an open door. The judge has read it by now."""


def name_the_permit(request: Request) -> None:
    """Name the permit the request presents on every audit record it makes, and none where the header holds no permit's id.

    Call it for every request, from the request's own task, before its caller is authenticated, so that the record of that
    names the permit too.
    """
    permit = _the_one(request.headers.getlist(_HEADER))
    acting_under(None if permit is None else ActingUnder(permit=str(permit), person=None))


async def judge_the_account(request: Request, caller: Caller | None, *, settings: Settings) -> None:
    """Hold `caller` to the permit the request presents, and refuse a machine account that needs one and presents none.

    Raises:
        InvalidInputError: The header names no permit, or is sent more than once.
        PermissionDeniedError: The account needs a permit and presents none, a person presents one, the door is closed to
            permits, or the permit does not stand for the account.
        UnsupportedOperationError: A permit is presented while authorization is off, so nothing would hold the request to it.
        ServiceUnavailableError: The declaration cannot be read, so nobody can tell whether the account needs a permit, or the
            database did not answer.
    """
    presented = request.headers.getlist(_HEADER)
    if not presented and not isinstance(caller, ServicePrincipal):
        return
    await name_the_door(request)
    permit = _the_one(presented)
    if presented and permit is None:
        _deny(caller_subject(caller), "permit_malformed")
        raise InvalidInputError(f"{_HEADER} holds the id of one permit, a uuid, and is sent once")
    if permit is not None and (caller is None or not settings.fga_enabled):
        _deny(caller_subject(caller), "authorization_off")
        raise UnsupportedOperationError("permits require OpenFGA (this stack runs auth-off)")
    if isinstance(caller, PersonPrincipal):
        _deny(caller.subject, "permit_from_a_person")
        raise PermissionDeniedError("a person acts in their own name and presents no permit")
    if isinstance(caller, ServicePrincipal):
        await _require_one_where_declared(caller, presented=permit is not None, declaration_file=settings.declaration_file)
        if permit is not None:
            admit_under(request, caller, await _standing(request, caller, permit))


def _deny(subject: str, reason: str) -> None:
    audit(AuditAction.AUTHZ, AuditOutcome.DENY, subject=subject, reason=reason)


def _the_one(presented: list[str]) -> UUID | None:
    """The permit's id, where the header was sent once and holds a uuid as one is written."""
    if len(presented) != 1:
        return None
    try:
        permit = UUID(presented[0])
    except ValueError:
        return None
    return permit if str(permit) == presented[0].lower() else None


async def _require_one_where_declared(caller: ServicePrincipal, *, presented: bool, declaration_file: str) -> None:
    if not declaration_file:
        return
    try:
        declared = await run_in_threadpool(declaration.load, declaration_file)
    except declaration.DeclarationUnreadableError as exc:
        log.exception("declaration_unreadable")
        _deny(caller.subject, "declaration_unreadable")
        raise ServiceUnavailableError("whether the account acts only under a permit cannot be told") from exc
    if not presented and caller.subject in declared.permit_only:
        _deny(caller.subject, "permit_required")
        raise PermissionDeniedError(_WITHOUT_ONE)


async def _standing(request: Request, caller: ServicePrincipal, permit: UUID) -> PresentedPermit:
    """The permit, once the door is open to one and it stands for `caller`."""
    if door_of(request) not in OPEN_DOORS:
        _deny(caller.subject, "door_closed_to_permits")
        raise PermissionDeniedError(_CLOSED)
    found = await read_standing(await get_database(request), permit, account=caller.subject)
    named = {"table": fga_ids.table_object, "namespace": fga_ids.namespace_object}
    objects = {named[covered.kind](str(covered.uuid)): covered for covered in found.objects}
    return PresentedPermit(
        id=permit,
        person=found.person,
        ends_at=found.ends_at,
        covered=frozendict({obj: covered.rung for obj, covered in objects.items()}),
        names=frozendict({obj: covered.name for obj, covered in objects.items()}),
    )


async def require_still_standing(request: Request, caller: Caller | None) -> None:
    """Refuse a request whose permit ended while its body arrived. Call it once the body is in.

    Asks nothing of a caller under no permit, nor at a route that declares no body, where the permit was read a moment ago.

    Raises:
        PermitEndedError: The permit was ended, or ran out.
        ServiceUnavailableError: The database did not answer.
    """
    if not isinstance(caller, ServicePrincipal) or caller.permit is None:
        return
    route = request.scope.get("route")
    if isinstance(route, APIRoute) and route.body_field is None:
        return
    await read_standing(await get_database(request), caller.permit.id, account=caller.subject)
