"""Whether a write may put what it read from locked tables where it writes.

Whoever reads a copy passes the locks on the copy, not those on what it came from. So the target of a write has to lie under every
lock that an input its run names lies under, or the writer has to manage each lock it lacks, since a manager could lift it anyway.
"""

from collections.abc import Mapping
from uuid import UUID

from lance_namespace import PermissionDeniedError
from sqlalchemy import text

from catalog.api.authz.decisions import Authorization, recording_outage, showing_labels
from catalog.api.dependencies import Resolver
from catalog.services import input_locks, locks
from catalog.services.input_locks import LockedInput, NamedLock
from catalog.services.table_claims import ResolvedTable
from lakehouse.governed import fga_ids, fga_reads
from lakehouse.governed.asker import Asker
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit


__all__ = ["LOCKED", "refuse_to_leave_locks"]

#: The relation on a table that holds while any lock reaches it, whoever asks.
LOCKED = "locked"
_LIFTS = "can_lift"


async def refuse_to_leave_locks(authz: Authorization, resolver: Resolver, *, inputs: Mapping[str, str], target: ResolvedTable) -> set[str]:
    """Refuse a write whose inputs lie under locks that `target` is not under, unless the writer manages them.

    Call it once the writer may read every input, because the refusal tells that one is locked. The locks are judged once:
    one placed on an input or lifted from the target afterwards does not stop the write.

    Args:
        authz: The OpenFGA client and the writer.
        resolver: The request's name resolver, with each answer to `LOCKED` that was asked beside the right to read.
        inputs: The name of each input but the target itself, by its uuid.
        target: What the name of the table written to resolved to. It need not exist yet, and then only the locks above its name count.

    Returns:
        The uuids of the inputs that ended meanwhile, on which nothing was judged.

    Raises:
        PermissionDeniedError: The writer does not manage a lock that the target lacks (under a permit: the account or the
            person does not), or OpenFGA holds a lock on an input that no row records.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    database = await resolver.database()
    where = fga_ids.canonical_object_id(target.segments)
    async with database.reading() as session:
        # Every statement reads one moment: the locks of a source that ends pass to its clone, and would be seen on neither.
        await (await session.connection()).execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        found = await input_locks.on_inputs(session, [UUID(table) for table in inputs], name=where, target=UUID(target.uuid) if target.uuid else None)
    under = {table: found[UUID(table)] for table in inputs if UUID(table) in found}
    if (stray := await _locked_past_the_doors(authz, resolver, under)) is not None:
        _audit_denied(authz.asker, resource=fga_ids.table_object(stray), relation=LOCKED, target=where)
        raise PermissionDeniedError(
            f"commit refused: the input {inputs[stray]!r} its run declares lies under a lock that was not placed at the catalog's doors; "
            "have a manager of the project's locks place it there"
        )
    if lacking := {lock: inputs[table] for table, one in under.items() for lock in one.lacking}:
        await _require_their_manager(authz, resolver, lacking, target=where)
    return inputs.keys() - under.keys()


async def _locked_past_the_doors(authz: Authorization, resolver: Resolver, under: Mapping[str, LockedInput]) -> str | None:
    """An input that OpenFGA holds locked while the rows know of no lock on it, or `None`."""
    held = {table: resolver.answered(LOCKED, fga_ids.table_object(table)) for table, one in under.items() if not one.recorded}
    # Under a permit nothing is asked beside the right to read.
    if unasked := [table for table, answer in held.items() if answer is None]:
        asker = fga_ids.user_object(authz.asker.subject)
        questions = {table: fga_reads.CheckQuestion(fga_user=asker, relation=LOCKED, obj=fga_ids.table_object(table)) for table in unasked}
        answer = fga_reads.check_each(authz.client, questions)
        held |= await recording_outage(answer, user=authz.asker, relation=LOCKED, obj=fga_ids.table_object(unasked[0]))
    return next((table for table, locked in held.items() if locked), None)


async def _require_their_manager(authz: Authorization, resolver: Resolver, lacking: Mapping[NamedLock, str], *, target: str) -> None:
    """Refuse unless the writer manages every lock of `lacking`, each given with an input that lies under it.

    Under a permit the account and the person both have to, and the refusal does not name the lock.
    """
    asker, permit = authz.asker, authz.asker.permit
    subjects = [asker.subject] if permit is None else [asker.subject, permit.person]

    def lifting(lock: NamedLock) -> set[tuple[str, str, str]]:
        return {(subject, _LIFTS, locks.lock_object(lock.definition)) for subject in subjects}

    def seeing(lock: NamedLock) -> set[tuple[str, str, str]]:
        if permit is not None:
            return set()
        return {(asker.subject, right.relation, right.obj) for right in showing_labels(lock.project, root=resolver.settings.fga_root_object)}

    asked = {" ".join(right): right for lock in lacking for right in lifting(lock) | seeing(lock)}
    questions = {key: fga_reads.CheckQuestion(fga_user=fga_ids.user_object(subject), relation=right, obj=obj) for key, (subject, right, obj) in asked.items()}
    first = locks.lock_object(next(iter(lacking)).definition)
    answers = await recording_outage(fga_reads.check_each(authz.client, questions), user=asker, relation=_LIFTS, obj=first)
    held = {right for key, right in asked.items() if answers[key]}

    refused = sorted((lock for lock in lacking if not lifting(lock) <= held), key=lambda lock: (lock.project, lock.name))
    for lock in refused:
        _audit_denied(asker, resource=locks.lock_object(lock.definition), relation=_LIFTS, target=target)
    if refused:
        said = f"the lock {refused[0].name!r}" if seeing(refused[0]) & held else "a lock"
        raise PermissionDeniedError(
            f"commit refused: the input {lacking[refused[0]]!r} its run declares lies under {said}, and {target!r} does not; "
            "lock it first, or have somebody who manages that lock write it"
        )
    for lock in lacking:
        audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=_LIFTS, subject=asker.subject, resource=locks.lock_object(lock.definition), table=target)


def _audit_denied(asker: Asker, *, resource: str, relation: str, target: str) -> None:
    audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation=relation, subject=asker.subject, resource=resource, table=target, lock="refused")
