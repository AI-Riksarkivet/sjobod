"""Who a question to OpenFGA is asked for: a principal, and the permit it acts under, if any.

A permit lets a machine account do a part of what a person may do. What it covers is told from the permit alone; what the
account and the person hold is OpenFGA's to say (`fga_reads`).
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from lance_namespace import PermissionDeniedError
from pydantic import BaseModel, ConfigDict


__all__ = ["Asker", "PermitRung", "PresentedPermit"]

#: The most a permit lets its account do on an object. The catalog's table of permits has a CHECK that names the same.
type PermitRung = Literal["describer", "reader", "writer"]

_HEIGHT: Final[frozendict[PermitRung, int]] = frozendict({"describer": 1, "reader": 2, "writer": 3})
#: The least rung that covers each relation. A relation that is not here is covered by no permit.
_LEAST: Final[frozendict[str, PermitRung]] = frozendict(
    {"can_get_metadata": "describer", "can_read_data": "reader", "can_vend_read": "reader", "can_write_data": "writer"}
)


class PresentedPermit(BaseModel):
    """A permit that stands, as a request of its account presents it."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    #: The principal key of the person who gave it.
    person: str
    #: When it runs out at the latest: it can be ended before.
    ends_at: datetime
    #: The rung on each object it is known to cover, by OpenFGA object.
    covered: frozendict[str, PermitRung]
    #: The name each object it was given on had then, by OpenFGA object. Another object may have the name now.
    names: frozendict[str, str]

    def covers(self, relation: str, obj: str) -> bool:
        """Whether the permit lets its account use `relation` on `obj`."""
        needed, held = _LEAST.get(relation), self.covered.get(obj)
        return needed is not None and held is not None and _HEIGHT[held] >= _HEIGHT[needed]

    def reaching(self, *chains: Iterable[str]) -> PresentedPermit:
        """The same permit, knowing that it also covers what is beneath an object it covers.

        Each of `chains` holds the objects above an object, outermost first, and the object itself last.
        """
        covered = dict(self.covered)
        for chain in chains:
            highest: PermitRung | None = None
            for obj in chain:
                own = self.covered.get(obj)
                if own is not None and (highest is None or _HEIGHT[own] > _HEIGHT[highest]):
                    highest = own
                if highest is not None:
                    covered[obj] = highest
        return self.model_copy(update={"covered": frozendict(covered)})


class Asker(BaseModel):
    """The principal a question is about, and the permit it acts under."""

    model_config = ConfigDict(frozen=True)

    subject: str
    permit: PresentedPermit | None = None

    @property
    def alone(self) -> str:
        """The principal key, for a question that no permit narrows.

        Raises:
            PermissionDeniedError: The principal acts under a permit, so an answer about it alone would say too much.
        """
        if self.permit is not None:
            raise PermissionDeniedError("this cannot be asked under a permit")
        return self.subject
