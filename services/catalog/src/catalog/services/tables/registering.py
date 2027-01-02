"""The steps that register a dataset that already exists as a table, and that undo a registration.

A registration claims the location with a row before it calls the backend, records on the row when the dataset is
admitted, and clears the step at the end. When a request stops half-way, the catalog completes a registration that was
admitted and whose name is there, and undoes any other. Nothing here checks the caller's permissions.
"""

import logging
from collections.abc import Collection
from functools import partial
from typing import Final, cast

from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    ConcurrentModificationError,
    DeregisterTableRequest,
    DescribeTableRequest,
    DescribeTableResponse,
    InternalError,
    InvalidInputError,
    InvalidTableStateError,
    LanceNamespace,
    PermissionDeniedError,
    RegisterTableRequest,
    UnsupportedOperationError,
)
from pydantic import BaseModel, ConfigDict, SkipValidation
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core import native, provenance_guard
from catalog.core.config import Settings
from catalog.core.formats import refuse_properties_kept_nowhere, reject_unsupported_properties
from catalog.core.modes import RegisterMode
from catalog.core.namespace import RegisteredDataset, registered_dataset_facts
from catalog.services import (
    clone_endings,
    commit_reconcile,
    commit_rows,
    ended_sources,
    locked_locations,
    object_endings,
    source_edges,
    table_bases,
    table_claims,
)
from catalog.services import table_rows as table_rows_catalog
from lakehouse.database import Database
from lakehouse.governed import fga_ids
from lakehouse.lancekit.base_refs import key_uri, store_of
from lakehouse.process.log_handler import said
from lakehouse.process.supervision import is_fault
from lakehouse.records import base_registry, table_rows, trash
from lakehouse.records.table_rows import claimed_path
from lakehouse.storage.options import StorageOptions


log = logging.getLogger(__name__)


def absolute_table_location(ns: LanceNamespace, segments: list[str]) -> str | None:
    """The table's absolute location as the backend describes it, or `None` when the backend cannot say.

    The location that `register_table` returns is only the caller's own relative path. A failed describe, a panic in native
    code included, is logged and does not raise, because the table is already registered.
    """
    try:
        described = cast("DescribeTableResponse", native.call(ns, "describe_table", DescribeTableRequest(id=segments)))  # typed by the method's name
    except BaseException as exc:
        if not is_fault(exc):
            raise
        log.warning("register_location_unresolved", extra={"table": segments, "error": said(exc)})
        return None
    return described.location or None


class Registration(BaseModel):
    """What the steps of one registration share."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    id: str
    segments: list[str]
    canonical: str
    table_uuid: str
    #: The location as the caller gave it, relative to the namespace's root.
    relative: str
    ns: SkipValidation[LanceNamespace]
    settings: Settings
    so: StorageOptions
    database: SkipValidation[Database]
    context: table_bases.RegistrationContext

    @property
    def location(self) -> str:
        """The table's absolute location.

        A `%` in the caller's location is part of a directory's name and is not decoded: the backend describes a table
        registered at `a%41` at `<root>/a%2541` (pylance 15.0.0).
        """
        root = self.context.root
        return key_uri(store_of(root), f"{claimed_path(root)}/{self.relative}")


#: The key a registration records on its row once its dataset is admitted. Without it, the catalog undoes the registration.
ADMITTED: Final = "admitted"


class AdmissionKeptError(Exception):
    """A registration failed, and what its admission took could not all be released.

    Its row keeps the location, and the catalog releases the rest and ends the row later.
    """

    def __init__(self, failure: Exception) -> None:
        super().__init__(f"the registration failed ({failure}) and what its admission took could not all be released")
        #: The error that stopped the registration, for the caller to answer with.
        self.failure = failure


class Admission(BaseModel):
    """An admitted registration: the step its row owes, the table's location, and what the admission took."""

    model_config = ConfigDict(frozen=True)

    owed: table_claims.Marked
    location: str
    admitted: table_bases.Admitted


def refuse_an_unservable_registration(body: RegisterTableRequest) -> None:
    """Refuse a request to register that this catalog does not serve.

    Raises:
        UnsupportedOperationError: The mode is `Overwrite`, which the backend would ignore, or there are table properties,
            which a register has nowhere to keep.
        InvalidInputError: The mode is unknown, or a property asks for another format or is a reserved key.
    """
    if RegisterMode.parse(body.mode) is RegisterMode.OVERWRITE:
        raise UnsupportedOperationError(
            "mode 'Overwrite' is not supported on this door: replacing a registration would detach bytes this "
            "catalog does not own from the table that currently points at them. Deregister the existing table "
            "first, then register the new location."
        )
    reject_unsupported_properties(body.properties)
    provenance_guard.refuse_reserved_keys(body.properties or {}, door="register properties")
    refuse_properties_kept_nowhere(body.properties, door="register")


async def converge_a_registration_made_again(registration: Registration, registered: str, *, table_uuid: str) -> None:
    """Write the base record of the table `table_uuid`, which is registered again at `registered`, the location it has.

    Nothing is written when the dataset is one a new registration would refuse. The caller answers that the table exists
    in every case.
    """
    try:
        facts = await run_in_threadpool(registered_dataset_facts, registered, registration.so)
    except Exception as exc:
        log.warning("register_converge_unjudged", extra={"table": registration.id, "location": registered, "error": said(exc)})
        raise
    if facts is None:
        return
    if facts.mixed:
        log.warning("register_converge_refused_mixed_file_versions", extra={"table": registration.id, "location": registered})
        return
    if not facts.stable_row_ids:
        log.warning("register_converge_refused_unstable_row_ids", extra={"table": registration.id, "location": registered})
        return
    await _converge_the_base_record(registration, registered, facts, table_uuid=table_uuid)


async def _converge_the_base_record(registration: Registration, registered: str, facts: RegisteredDataset, *, table_uuid: str) -> None:
    """Record the dataset's bases and claim its data directories, or log why nothing is recorded."""
    # Only a new registration tags a clone's sources. A record without those tags would name versions that nothing keeps, so
    # a clone without its record must be deregistered and registered again.
    clone = await run_in_threadpool(partial(table_bases.clone_of, facts.clone, facts.bases, location=registered, context=registration.context))
    if clone.sources:
        log.warning("register_converge_refused_clone", extra={"table": registration.id, "location": registered})
        return
    unsanctioned = False
    entries: list[base_registry.RecordedBase] = []
    try:
        entries = await run_in_threadpool(
            partial(
                table_bases.entries_for_registration,
                registered,
                facts.bases,
                database=registration.context.database,
                configured=registration.context.configured,
                data_allowlist=registration.context.data_allowlist,
                clone=clone,
            )
        )
    except InvalidInputError:
        unsanctioned = True
    if unsanctioned:
        log.warning("register_converge_refused_unrecorded_bases", extra={"table": registration.id, "location": registered})
        return
    held = False
    try:
        await run_in_threadpool(partial(table_bases.claim_registered_directories, registration.context, entries, table_uuid=table_uuid))
    except InvalidInputError, locked_locations.LocationLockedError, PermissionDeniedError:
        held = True
    if held:
        return
    async with registration.database.writing() as session:
        await locked_locations.forget(session, await locked_locations.hold_on_directories_of(session, table_uuid))
    await run_in_threadpool(base_registry.claim_bases, registration.context.database, registered, entries)
    log.info("register_converged_base_record", extra={"table": registration.id, "location": registered})


async def deregister(registration: Registration) -> None:
    """Remove the name this registration made. The data was there before it and must stay, so do not drop the table."""
    await run_in_threadpool(native.call, registration.ns, "deregister_table", DeregisterTableRequest(id=registration.segments))


async def release_the_location(registration: Registration, owed: table_claims.Marked | None) -> None:
    """End the row this registration claimed, and the records kept under its uuid.

    `owed` is `None` when the claim was refused. A row at the location is then another table's.
    """
    if owed is not None:
        await run_in_threadpool(table_claims.end, registration.database, owed)
    await object_endings.end_what_it_keeps(registration.database, "table", uuid=registration.table_uuid, files_stay=True)


async def detach_the_registration(registration: Registration, owed: table_claims.Marked | None) -> None:
    """Remove the table's name and end the row its registration claimed."""
    await deregister(registration)
    await release_the_location(registration, owed)


async def require_registered_where_claimed(registration: Registration, owed: table_claims.Marked) -> str:
    """The registered table's location, checked against the one its row claimed.

    When the backend cannot describe the table, the claimed location is returned without the check.

    Raises:
        InternalError: The backend has the table at another location.
    """
    described = await run_in_threadpool(absolute_table_location, registration.ns, registration.segments)
    if described is None:
        return registration.location
    if claimed_path(described) != owed.row.path:
        log.error("register_resolved_elsewhere", extra={"table": registration.id, "claimed": owed.row.path, "described": claimed_path(described)})
        raise InternalError(f"the backend resolved {registration.id} at another location than the one its row claimed")
    return described


async def claim_the_location(registration: Registration, *, reads: set[str], asked: Collection[str] = ()) -> table_claims.Marked:
    """Claim the table's location with a new row, and lead every lock on the files there and on the tables it `reads` to it.

    `reads` holds the uuids of the tables it was cloned from, and `asked` the projects whose locks the caller may register
    under. A refusal leaves no row. The locks on the files reach the table once `lay_its_locks` has run.

    Raises:
        LocationLockedError: A lock of a project that is not in `asked` covers the files.
        InvalidInputError: Another table, a dropped one included, has the location, one that contains it or one inside it.
        ConcurrentModificationError: Another claim held an overlapping location for too long, a clone that was at the
            location is still being ended, or a chain of clones would be too long for a lock to follow.
        ServiceUnavailableError: The store, the catalog's database or OpenFGA did not answer.
    """
    # The dataset's versions up to now were not committed through the catalog. The commit reconciler reads a table as soon
    # as it has a row, so the marks that tell it where to start are written in the row's own transaction.
    heads = await run_in_threadpool(commit_reconcile.registered_heads, registration.location, registration.so)
    context = registration.context

    async def once_it_has_a_row(session: AsyncSession) -> None:
        await locked_locations.take_up(session, registration.table_uuid, table=registration.canonical, location=registration.location, asked=asked)
        await commit_rows.raise_marks(session, table_uuid=registration.table_uuid, refs=heads)
        # Ask only once the row is there, so that this registration and the end of a clone at the location cannot miss each
        # other. That clone may still have tags with the names this one would take.
        await clone_endings.refuse_registration_while_ending(session, registration.location)
        await source_edges.name_what_it_reads(session, registration.table_uuid, reads=reads)
        # Nobody holds anything on the table yet, and a record that an earlier clone left here lets its rows be read as soon as
        # somebody does.
        await source_edges.stand(session, context.client, registration.table_uuid, location=registration.location, reads=reads, actor=context.actor)

    try:
        return await run_in_threadpool(
            partial(
                table_claims.claim,
                registration.database,
                registration.location,
                table_uuid=registration.table_uuid,
                table=registration.canonical,
                laid_out=False,
                step="register",
                # Whoever changes a lock holds its places before it claims a path or holds the row of any table.
                first=partial(locked_locations.hold, paths=[registration.location]),
                then=once_it_has_a_row,
            )
        )
    except table_rows_catalog.LocationHeldError as held:
        log.warning("register_refused_held_location", extra={"table": registration.id, "location": held.path, "holder": held.holder})
        raise table_bases.occupied_location_refusal(registration.relative) from None


async def lay_its_locks(registration: Registration) -> None:
    """Write the edges of the locks the table took over with the files. Call it before anybody holds a grant on the table.

    Raises:
        ConcurrentModificationError: Another request held one of its locks past the wait.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    if (client := registration.context.client) is not None:
        await ended_sources.lay(client, registration.database, [fga_ids.table_object(registration.table_uuid)])


async def admit_the_registration(registration: Registration, owed: table_claims.Marked, asked: set[str], *, managed: Collection[str] = ()) -> Admission:
    """Judge the registered dataset and admit it.

    `asked` holds the uuids of the clone sources that the caller's permission was checked for, and `managed` the projects whose
    locks the caller may register under.

    Raises:
        LocationLockedError: A lock that went with its project covers a data directory, and the table's project is not in
            `managed`. Nothing stays admitted, and the call can be made again.
    """
    verdict = await run_in_threadpool(
        table_bases.judge_registered_table,
        registration.ns,
        registration.so,
        registration.segments,
        context=registration.context,
    )
    # Another table may have taken a source's place since the permission check. Nobody checked whether the caller may tag it.
    if unasked := [source for source in verdict.sources if source.table_uuid not in asked]:
        log.warning("register_refused_unasked_clone_source", extra={"table": registration.id, "sources": [source.table for source in unasked]})
        raise table_bases.refused_clone(unasked[0].location)
    admitted = await run_in_threadpool(
        partial(
            table_bases.admit_registered_table,
            registration.so,
            verdict=verdict,
            clone_uuid=registration.table_uuid,
            context=registration.context,
            managed=managed,
        )
    )
    return Admission(owed=owed, location=verdict.location, admitted=admitted)


async def record_the_admission(registration: Registration, admission: Admission) -> None:
    """Record on the row that the dataset was admitted, after which the catalog completes the registration if the request stops.

    Call it only once the registration's event is stored, since the catalog does not store one when it completes it.

    Raises:
        ConcurrentModificationError: The catalog settled the registration meanwhile. What the admission took is released.
        AdmissionKeptError: The record failed, and what the admission took could not all be released.
    """
    owed = admission.owed
    try:
        recorded = await run_in_threadpool(table_claims.record, registration.database, owed, {ADMITTED: True})
    except Exception as failure:
        await _release_or_leave(registration, admission, failure)
        raise
    if not recorded:
        log.error("register_settled_by_the_catalog", extra={"table": registration.id})
        settled = ConcurrentModificationError(f"the registration of {registration.id} was settled by the catalog while it was being admitted")
        await _release_or_leave(registration, admission, settled)
        raise settled


async def _release_the_admission(registration: Registration, admission: Admission) -> None:
    await run_in_threadpool(
        partial(table_bases.release_admitted, admission.admitted, clone_location=admission.location, so=registration.so, context=registration.context)
    )


async def _release_or_leave(registration: Registration, admission: Admission, failure: Exception) -> None:
    """Release what the admission took, after `failure` stopped the registration.

    Raises:
        AdmissionKeptError: A release failed. The step is left to the catalog.
    """
    try:
        await _release_the_admission(registration, admission)
    except Exception as kept:
        log.error("register_admission_kept", extra={"table": registration.id, "error": said(kept)})
        await run_in_threadpool(table_claims.leave_to_the_catalog, registration.database, admission.owed)
        raise AdmissionKeptError(failure) from kept


async def settle_the_registration(registration: Registration, admission: Admission) -> None:
    """Clear the registration from the admitted table's row. A failure is logged, and the catalog completes it later."""
    try:
        settled = await run_in_threadpool(table_claims.settle, registration.database, admission.owed)
    except Exception as exc:  # noqa: BLE001 — the table is registered, owned and announced
        log.warning("register_left_owed", extra={"table": registration.id, "error": said(exc)})
        return
    if not settled:
        # The request took longer than its lease. The catalog found the registration admitted and completed it.
        log.warning("register_settled_by_the_catalog", extra={"table": registration.id})


async def undo_the_admitted_registration(registration: Registration, admission: Admission) -> None:
    """Remove the admitted table's name, release what its admission took, then end its row, in that order.

    A table with a name needs its base record. The row goes last, because a clone tag that could not be released must keep
    the location taken: the next clone registered there could need a tag of the same name.
    """
    await deregister(registration)
    await _release_the_admission(registration, admission)
    await release_the_location(registration, admission.owed)


class DropToRestore(BaseModel):
    """The trash record that an undrop restores."""

    model_config = ConfigDict(frozen=True)

    record: trash.TrashRecord
    uuid: str
    #: The uuid of the table that has the name now, or `None`.
    standing: str | None = None


async def take_the_location_back(database: Database, *, location: str, canonical: str, record_uuid: str) -> None:
    """Refuse an undrop when another table has the location. Two tables would otherwise share one dataset.

    Raises:
        InvalidTableStateError: Another table's row holds the location.
        ServiceUnavailableError: The catalog's database did not answer.
    """
    async with database.reading() as session:
        held = await table_rows.at_path(session, location=location)
    if held is not None and held.uuid != record_uuid:
        log.warning("undrop_refused_held_location", extra={"table": canonical, "location": location, "holder": held.name})
        raise InvalidTableStateError(f"cannot undrop {canonical}: its location is now held by another table")
