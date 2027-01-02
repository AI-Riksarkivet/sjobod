"""The storage credential the Lance Namespace's own doors answer beside a table, as the caller's permissions allow."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from lance_namespace import InternalError, LanceNamespace, LanceNamespaceError, PermissionDeniedError

from catalog.api.authz import write_doors
from catalog.api.authz.context import AuthzContext
from catalog.api.authz.decisions import authorization, require_audited, said_of_the_wait
from catalog.api.authz.objects import within
from catalog.api.authz.rungs import VEND_UPKEEP_RELATION
from catalog.api.dependencies import Resolver
from catalog.api.permit_standing import read_standing
from catalog.core import write_judge
from catalog.core.base_judge import BaseJudge
from catalog.core.config import Settings
from catalog.core.vending import (
    CredentialVendor,
    ModeBVendor,
    Tier,
    VendableBases,
    VendedSession,
    dataset_facts,
    require_vendable_bases,
    role_session_name,
    unsanctioned_bases,
    vend_or_refuse,
)
from catalog.services import locks
from catalog.services.project_gates import ProjectWaitsForLocksError
from catalog.services.table_claims import DoorTable
from lakehouse.governed import fga_ids
from lakehouse.governed.asker import PresentedPermit
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.store_session import SHORTEST_SESSION_SECONDS


log = logging.getLogger(__name__)


def store_address(vendor: CredentialVendor) -> dict[str, str] | None:
    """The storage options of an answer that holds no key, or `None` where the catalog gives out no credentials.

    A Lance client that is not told the store asks AWS for the bucket.
    """
    options = vendor.store_options()
    return None if options is None else options.in_clear()


async def vend_on_spec_door(
    ns: LanceNamespace,
    *,
    door: str,
    segments: list[str],
    table_uuid: str,
    location: str,
    context: AuthzContext,
    resolver: Resolver,
    so: StorageOptions,
    vendor: CredentialVendor,
    judge: BaseJudge,
    asked: bool,
    table: DoorTable | None = None,
) -> dict[str, str] | None:
    """Issue the strongest storage credential the caller's permissions on the table allow, and audit it.

    A Lance client given none signs with whatever its environment holds, so one is offered unasked. When it was not asked
    for (`asked` is false), a refusal or a failure is logged and `None` returned, so that a metadata read does not fail
    with the object store.

    `None` is also the answer, asked or not, to somebody whom the locks on the table have cleared and do not name for upkeep, and
    for a table that only the catalog may read (`_vendable_bases`).

    The store knows nothing of a permit, and a credential it gave cannot be taken back. So one given under a permit only
    reads, lasts the shortest time a store gives one for, and is withheld where it would outlive the permit and where the
    permit ended while the table was opened.

    `table` is the one the door acts on, or `None` where the door has just made it, so that it cannot be moving.

    Raises:
        PermissionDeniedError: The caller asked, and may not read the table's data, or its permit ended or ends too soon.
        LanceNamespaceError: The caller asked, and the credential was refused or could not be issued.
    """
    permit = None if context.token is None else context.token.asker.permit
    try:
        bases = await run_in_threadpool(_vendable_bases, location, context.settings, so, judge=judge)
        if bases is None or isinstance(vendor, ModeBVendor):
            return None
        tier = await write_doors.spec_vend_tier(context, resolver=resolver, ns=ns, segments=segments, table_uuid=table_uuid, door=door)
        subject, resource = caller_subject(context.token), fga_ids.table_object(table_uuid)
        if tier is None:
            if asked:
                await _require_rows(context, resolver, segments=segments, obj=resource)
            return None
        if tier == "write" and table is not None:
            await run_in_threadpool(table.require_staying)
        lock = await naming_locks(resolver, segments=segments, table_uuid=table_uuid) if resolver.answered(VEND_UPKEEP_RELATION, resource) else None
        mint = partial(_mint, location, tier=tier, bases=bases, vendor=vendor, session_name=role_session_name(subject))
        if permit is None:
            vended = await run_in_threadpool(mint)
        else:
            # Opening the dataset took a while, and the store would honour the credential after the permit ended.
            await read_standing(await resolver.database(), permit.id, account=subject)
            vended = await _mint_within(permit, mint)
        if vended is None and permit is not None and asked:
            audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation="can_read_data", subject=subject, resource=resource, reason="permit_ends_too_soon")
            raise PermissionDeniedError("the permit has less time left than a storage credential lasts")
    except LanceNamespaceError:
        if asked:
            raise
        log.warning("spec_vend_skipped", extra={"door": door, "table": "/".join(segments)}, exc_info=True)
        return None
    if vended is None:
        return None
    audit(AuditAction.VEND_CREDENTIALS, AuditOutcome.SUCCESS, subject=subject, resource=resource, tier=tier, door=door, lock=lock)
    # The secrets leave the catalog in this answer and nowhere else. Lance clients look for the expiry among the options.
    return {**vended.as_storage_options().in_clear(), "expires_at_millis": str(vended.expires_at_millis)}


async def naming_locks(resolver: Resolver, *, segments: list[str], table_uuid: str) -> str | None:
    """The `lock` field of the audit record of a credential given for upkeep: every lock on the table, which all name its account.

    `None` where the last lock was lifted since OpenFGA answered.

    Raises:
        ServiceUnavailableError: The locks could not be read, so the credential is not given.
    """
    database = await resolver.database()
    async with database.reading() as session:
        lying = await locks.lying_on(session, segments, table_uuid=UUID(table_uuid))
    return ",".join(sorted({one.lock for one in lying})) or None


async def _require_rows(context: AuthzContext, resolver: Resolver, *, segments: list[str], obj: str) -> None:
    """Refuse a caller who asked for a credential and may not read the table's rows either, audited.

    One who may read them is under a lock that has cleared it: it gets no files, and reads through the catalog's own doors.

    Raises:
        PermissionDeniedError: The caller may not read the table's rows.
        ProjectWaitsForLocksError: The same, and `said_of_the_wait` tells the caller of the project's wait.
        InternalError: Authorization is off, so nobody can have been refused.
    """
    if (authorized := authorization(context)) is None:
        raise InternalError("a credential was refused for want of a permission while authorization is off")
    relation, label = "can_read_data", f"table:{fga_ids.canonical_object_id(segments)}"
    user = await within(resolver, authorized.asker, segments, obj=obj)
    try:
        await require_audited(authorized.client, user=user, relation=relation, obj=obj, label=label)
    except PermissionDeniedError as exc:
        named = write_judge.Named(kind="table", segments=tuple(segments))
        waits = await said_of_the_wait(authorized.client, resolver, user=user, named=named, relation=relation)
        refusal = f"{relation} required on {label} to vend credentials"
        raise (ProjectWaitsForLocksError(f"{refusal}: {waits}") if waits else PermissionDeniedError(refusal)) from exc


async def _mint_within(permit: PresentedPermit, mint: Callable[..., VendedSession | None]) -> VendedSession | None:
    """A new credential of the shortest life, or `None` where it would outlive `permit` by this pod's clock or by the store's."""
    if datetime.now(UTC) + timedelta(seconds=SHORTEST_SESSION_SECONDS) > permit.ends_at:
        return None
    vended = await run_in_threadpool(mint, seconds=SHORTEST_SESSION_SECONDS)
    if vended is None or vended.expires_at_millis > permit.ends_at.timestamp() * 1000:
        return None
    return vended


def _vendable_bases(location: str, settings: Settings, so: StorageOptions, *, judge: BaseJudge) -> VendableBases | None:
    """The storage locations a credential for the table grants, or `None` where only the catalog may read it.

    That is so for a table with a classified column, which no storage grant can leave out since any file may hold it, for
    one that reads another table's files, as a clone does, and for one with an approved location that a storage policy
    cannot name.

    Raises:
        InvalidTableStateError: The table names a location the catalog did not approve.
    """
    facts = dataset_facts(location, so)
    bases = require_vendable_bases(location, facts, judge)
    if facts.classified or bases.reads_another_table or unsanctioned_bases(location, bases.bases, settings.multibase_data_base_list):
        return None
    return bases


def _mint(location: str, *, tier: Tier, bases: VendableBases, vendor: CredentialVendor, session_name: str, seconds: int | None = None) -> VendedSession | None:
    """A new credential, which lasts `seconds` or as long as the catalog is set to give one."""
    return vend_or_refuse(
        vendor,
        table_location=location,
        tier=tier,
        session_name=session_name,
        bases=bases.bases,
        data_directories=bases.data_directories,
        seconds=seconds,
    )
