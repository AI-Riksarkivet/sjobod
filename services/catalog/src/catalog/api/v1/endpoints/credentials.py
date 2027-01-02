"""The endpoint that vends short-lived storage credentials for one table, for a client that reads and writes the store itself.

The router asks the permission of the requested tier before this endpoint runs, and the store then allows the credential
only what that tier may change (ADR 0170).
"""

import logging
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from lance_namespace import InvalidTableStateError
from pydantic import BaseModel, ConfigDict

from catalog.api.authz.context import AuthzContextDep
from catalog.api.authz.decisions import authorization
from catalog.api.authz.rungs import VEND_FILES_RELATIONS
from catalog.api.authz.write_doors import tends_under_locks
from catalog.api.dependencies import DatabaseDep, DoorTableDep, ResolverDep, SettingsDep, VendorDep
from catalog.api.security import CurrentSubject, CurrentToken
from catalog.api.table_credentials import naming_locks
from catalog.core.vending import (
    Tier,
    dataset_facts,
    requested_tier,
    require_vendable_bases,
    role_session_name,
    unsanctioned_bases,
    vend_or_refuse,
)
from catalog.core.version_retention import recorded_branch
from catalog.schemas import CredentialResponse, VendedCredentials
from lakehouse.governed import fga_ids
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.records import maintenance_policies


log = logging.getLogger(__name__)


management_router = APIRouter(prefix="/management/v1/table", tags=["credentials"])


async def require_reclaimable_history(request: Request, table: DoorTableDep, resolver: ResolverDep, *, database: DatabaseDep) -> None:
    """Refuse the maintain tier for a table whose maintenance policy keeps its whole history, which the tier could delete.

    Raises:
        InvalidTableStateError: The table's policy keeps its whole history (code 19).
        ServiceUnavailableError: The policy could not be read.
    """
    if requested_tier(request.query_params) != "maintain":
        return
    namespace_uuids = await resolver.ancestor_uuids(table.resolved.segments)
    async with database.reading() as session:
        policy = await maintenance_policies.governing_policy(
            session, table_uuid=table.resolved.require_uuid(), namespace_uuids=namespace_uuids, location=table.location
        )
    if policy is not None and policy.keeps_whole_history:
        raise InvalidTableStateError("the table's maintenance policy keeps its whole history, so no credential that could delete or rewrite it is vended")


class UnderLock(BaseModel):
    """What the locks on the table mean for the credential asked for."""

    model_config = ConfigDict(frozen=True)

    #: The caller may use the rows, and a lock on the table does not name it for upkeep, so it is not given the files.
    files_withheld: bool = False
    #: What the audit record says of the locks where they name the caller for upkeep (`naming_locks`).
    lock: str | None = None


async def judge_the_locks(request: Request, table: DoorTableDep, resolver: ResolverDep, *, context: AuthzContextDep) -> UnderLock:
    """Whether the caller, whom the router let pass, is also given the files.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer, or the locks that name an upkeep account could not be read.
    """
    tier = requested_tier(request.query_params)
    if (authz := authorization(context)) is None or tier == "maintain":
        return UnderLock()
    table_uuid = table.resolved.require_uuid()
    obj = fga_ids.table_object(table_uuid)
    if tier is not None and resolver.answered(VEND_FILES_RELATIONS[tier], obj) is True:
        return UnderLock()
    if not await tends_under_locks(authz.client, resolver, user=authz.asker, obj=obj):
        return UnderLock(files_withheld=True)
    return UnderLock(lock=await naming_locks(resolver, segments=table.resolved.segments, table_uuid=table_uuid))


@management_router.post("/{id}/credentials", response_model_exclude_none=True, dependencies=[Depends(require_reclaimable_history)])
async def vend_credentials(
    *,
    id: str,  # noqa: ARG001
    table: DoorTableDep,
    settings: SettingsDep,
    token: CurrentToken,
    subject: CurrentSubject,
    vendor: VendorDep,
    under: Annotated[UnderLock, Depends(judge_the_locks)],
    tier: Annotated[
        Tier,
        Query(
            description="What the credential may do. `read` reads the table and needs `can_read_data`, or on a locked table "
            "`can_vend_upkeep`, which a reader and maintainer holds that every lock on it names for upkeep. `write` also puts "
            "data, transaction, deletion and index files and a staged manifest, which the `CreateTableVersion` operation then "
            "commits, and needs `can_write_data`. An account that only compacts is given one by the `DescribeTable` operation. "
            "`maintain` reads every file of the table and deletes any of them, the branches' files included, but not the "
            "entries under `_refs/` that define its tags and branches. It puts nothing, and needs `can_vend_maintain`, which "
            "the platform's own maintenance alone holds."
        ),
    ] = "read",
    branch: Annotated[
        str,
        Query(
            description="The branch the credential is for. Writes and deletes are then limited to that branch's own files under "
            "`<table>/tree/<branch>/`, and the rest of the table is read-only. Omit for main."
        ),
    ] = "",
) -> CredentialResponse:
    """Vend a short-lived storage credential for one table.

    Requires the permission of the tier asked for. With `mode` `direct`, the answer holds storage options limited to
    the table's files, the table's `location`, and the version a writer's commit follows. With `mode` `server_mediated`
    it holds no credential: read and write the table through its data endpoints. That is the answer in an estate that
    vends none, for a locked table to whoever its locks have cleared and do not name for upkeep, and to anyone but the
    platform's own maintenance for a table with a classified column, for one that reads another table's files, as a clone
    does, and for one that keeps files where no credential can be given.

    Refused with 404 when the branch does not exist, and when the table does not or the caller cannot see it (403 where
    the caller sees nothing above it); with 409 when the table was replaced while the call ran, when it refers
    to a storage location the catalog has not approved for it, for the `write` tier while the table, or one that it
    reads as a clone, moves to another namespace (code 14), and for the `maintain` tier when its maintenance policy
    keeps the whole history (code 19); and with 503 when the store does not issue the credential.
    """
    location = table.location
    # `main` is the table itself, which no branch list names.
    branch = recorded_branch(branch) or ""
    try:
        # Refuses an unknown branch before anything is issued: a credential for a branch that does not exist could write
        # files that no manifest refers to, under a name somebody may create later.
        facts = await run_in_threadpool(partial(dataset_facts, location, settings.storage_options(), branch=branch))
        # A writer can put any path in its manifest as a base, and reading through it would hand over another table's bytes,
        # so an unapproved base is refused before either answer below.
        bases = await run_in_threadpool(require_vendable_bases, location, facts, table.judge)
    except Exception:
        await run_in_threadpool(table.require_held)
        raise
    if tier == "write":
        await run_in_threadpool(table.require_staying)
    await run_in_threadpool(table.require_held)
    # Refuses a table without a uuid before anything is issued.
    table_uuid = table.resolved.require_uuid()
    if under.files_withheld:
        log.info("vend_server_mediated_locked", extra={"location": location})
        return CredentialResponse(mode="server_mediated", file_format=facts.file_format)
    # The maintenance identity already reads every byte of the estate, and could reclaim nothing without a credential, so
    # no server-mediated answer below applies to it.
    to_a_client = tier != "maintain"
    # A credential covers whole files, and Lance may write a classified column into the same file as others, so no policy can
    # leave the column out. The data endpoints do not mask it either; they only keep the files from leaving.
    if to_a_client and facts.classified:
        log.info("vend_server_mediated_classified_columns", extra={"location": location, "columns": list(facts.classified)})
        return CredentialResponse(mode="server_mediated", file_format=facts.file_format)
    if to_a_client and bases.reads_another_table:
        log.info("vend_server_mediated_reads_another_table", extra={"location": location})
        return CredentialResponse(mode="server_mediated", file_format=facts.file_format)
    # Every base here is approved, but the credential can cover only those under the table or on the operator's list.
    if to_a_client and (missed := unsanctioned_bases(location, bases.bases, settings.multibase_data_base_list)):
        log.info("vend_server_mediated_unreachable_bases", extra={"location": location, "bases": list(missed)})
        return CredentialResponse(mode="server_mediated", file_format=facts.file_format)
    vended = await run_in_threadpool(
        partial(
            vend_or_refuse,
            vendor,
            table_location=location,
            tier=tier,
            session_name=role_session_name(subject),
            bases=bases.bases,
            data_directories=bases.data_directories,
            branch=branch,
        )
    )
    # The secret leaves the catalog in this answer only, so it is built before the audit record says it was issued.
    creds = None if vended is None else VendedCredentials(storage_options=vended.as_storage_options().in_clear(), expires_at_millis=vended.expires_at_millis)
    mode = "server_mediated" if creds is None else "direct"
    if mode == "direct":
        obj = fga_ids.table_object(table_uuid)
        audit(AuditAction.VEND_CREDENTIALS, AuditOutcome.SUCCESS, subject=caller_subject(token), resource=obj, tier=tier, door="credentials", lock=under.lock)
    return CredentialResponse(mode=mode, credentials=creds, location=location, read_version=facts.read_version, file_format=facts.file_format)
