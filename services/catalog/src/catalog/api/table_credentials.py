"""The storage credential the Lance Namespace's own doors answer beside a table, as the caller's permissions allow."""

import logging
from functools import partial

from fastapi.concurrency import run_in_threadpool
from lance_namespace import LanceNamespace, LanceNamespaceError, PermissionDeniedError

from catalog.api.authz import write_doors
from catalog.api.authz.context import AuthzContext
from catalog.api.dependencies import Resolver
from catalog.core.base_judge import BaseJudge
from catalog.core.config import Settings
from catalog.core.vending import (
    CredentialVendor,
    ModeBVendor,
    Tier,
    VendableBases,
    dataset_facts,
    require_vendable_bases,
    role_session_name,
    unsanctioned_bases,
    vend_or_refuse,
)
from lakehouse.governed import fga_ids
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.storage.options import StorageOptions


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
) -> dict[str, str] | None:
    """Issue the strongest storage credential the caller's permissions on the table allow, and audit it.

    A Lance client given none signs with whatever its environment holds, so one is offered unasked. When it was not asked
    for (`asked` is false), a refusal or a failure is logged and `None` returned, so that a metadata read does not fail
    with the object store.

    Raises:
        PermissionDeniedError: The caller asked, and may not read the table's data.
        LanceNamespaceError: The caller asked, and the credential was refused or could not be issued.
    """
    try:
        bases = await run_in_threadpool(_vendable_bases, location, context.settings, so, judge=judge)
        if bases is None or isinstance(vendor, ModeBVendor):
            return None
        tier = await write_doors.spec_vend_tier(context, resolver=resolver, ns=ns, segments=segments, table_uuid=table_uuid, door=door)
        subject, resource = caller_subject(context.token), fga_ids.table_object(table_uuid)
        if tier is None:
            if asked:
                name = fga_ids.canonical_object_id(segments)
                audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation="can_read_data", subject=subject, resource=resource, table=name)
                raise PermissionDeniedError(f"can_read_data required on table:{name} to vend credentials")
            return None
        options = await run_in_threadpool(partial(_mint, location, tier=tier, bases=bases, vendor=vendor, session_name=role_session_name(subject)))
    except LanceNamespaceError:
        if asked:
            raise
        log.warning("spec_vend_skipped", extra={"door": door, "table": "/".join(segments)}, exc_info=True)
        return None
    if options is not None:
        audit(AuditAction.VEND_CREDENTIALS, AuditOutcome.SUCCESS, subject=subject, resource=resource, tier=tier, door=door)
    return options


def _vendable_bases(location: str, settings: Settings, so: StorageOptions, *, judge: BaseJudge) -> VendableBases | None:
    """The storage locations a credential for the table grants, or `None` where only the catalog may read it.

    That is so for a table with a classified column, which no storage grant can leave out since any file may hold it, and
    for one with an approved location that a storage policy cannot name.

    Raises:
        InvalidTableStateError: The table names a location the catalog did not approve.
    """
    facts = dataset_facts(location, so)
    bases = require_vendable_bases(location, facts, judge)
    if facts.classified or unsanctioned_bases(location, bases.bases, settings.multibase_data_base_list):
        return None
    return bases


def _mint(location: str, *, tier: Tier, bases: VendableBases, vendor: CredentialVendor, session_name: str) -> dict[str, str] | None:
    """The storage options of a new credential, with `expires_at_millis` among them, where Lance clients look for it."""
    vended = vend_or_refuse(vendor, table_location=location, tier=tier, session_name=session_name, bases=bases.bases, data_directories=bases.data_directories)
    if vended is None:
        return None
    # The secrets leave the catalog in this answer and nowhere else.
    return {**vended.as_storage_options().in_clear(), "expires_at_millis": str(vended.expires_at_millis)}
