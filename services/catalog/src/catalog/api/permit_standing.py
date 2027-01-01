"""Whether the permit a machine account acts under stands now, read from the database at each question and audited."""

from functools import partial
from typing import Final, Literal
from uuid import UUID

from lance_namespace import PermissionDeniedError, ServiceUnavailableError

from catalog.services import permits
from lakehouse.database import Database
from lakehouse.governed.audit import ActingUnder, AuditAction, AuditOutcome, acting_under, audit
from lakehouse.problems.ns_errors import ProblemExtensions


__all__ = ["PermitEndedError", "read_standing", "require_standing"]

#: Told alike for a permit that does not exist and for another account's, or the door would tell which ids exist.
_NOT_THIS_ACCOUNTS: Final = "the permit this request presents does not stand for this account"


class PermitEndedError(ProblemExtensions, PermissionDeniedError):
    """The account's own permit no longer stands (403); `permit_state` says whether it was ended or ran out."""

    def __init__(self, state: Literal["ended", "expired"]) -> None:
        super().__init__("the permit was ended" if state == "ended" else "the permit ran out")
        self.extensions = {"permit_state": state}


async def read_standing(database: Database, permit: UUID, *, account: str) -> permits.Permit:
    """The permit as the database has it now, once it stands for `account`. One statement.

    Raises:
        PermissionDeniedError: There is no such permit, or it names another account.
        PermitEndedError: The permit was ended, or ran out.
        ServiceUnavailableError: The database did not answer.
    """
    try:
        async with database.reading() as session:
            found = await permits.presented(session, permit, by=account)
    except ServiceUnavailableError:
        _audit_unread(account)
        raise
    return _standing(found, permit, account=account)


def require_standing(database: Database, permit: UUID, *, account: str) -> None:
    """`read_standing` from a worker thread. Blocking.

    Raises:
        PermissionDeniedError: There is no such permit, or it names another account.
        PermitEndedError: The permit was ended, or ran out.
        ServiceUnavailableError: The database did not answer.
    """
    try:
        found = database.read_blocking(partial(permits.presented, permit=permit, by=account))
    except ServiceUnavailableError:
        _audit_unread(account)
        raise
    _standing(found, permit, account=account)


def _standing(found: permits.Permit | None, permit: UUID, *, account: str) -> permits.Permit:
    if found is None:
        _deny(account, "permit_unknown")
        raise PermissionDeniedError(_NOT_THIS_ACCOUNTS)
    acting_under(ActingUnder(permit=str(permit), person=found.person))
    if found.account != account:
        _deny(account, "permit_of_another_account")
        raise PermissionDeniedError(_NOT_THIS_ACCOUNTS)
    if found.state != "standing":
        _deny(account, f"permit_{found.state}")
        raise PermitEndedError(found.state)
    return found


def _audit_unread(account: str) -> None:
    audit(AuditAction.AUTHZ, AuditOutcome.FAILURE, subject=account, reason="permit_unread")


def _deny(account: str, reason: str) -> None:
    audit(AuditAction.AUTHZ, AuditOutcome.DENY, subject=account, reason=reason)
