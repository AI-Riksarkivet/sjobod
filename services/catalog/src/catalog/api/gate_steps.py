"""The step a project's gate owes to OpenFGA, taken by the request that changed it or, where that stopped, by the timer.

A step brings OpenFGA to what the project's row says, which it holds until it ends. So it can be taken again at any time.
"""

import logging

from lance_namespace import ServiceUnavailableError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple

from catalog.api.authz import decisions
from catalog.api.authz.context import AuthzContext
from catalog.services import locks, project_gates
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.fga_writes import TupleOrigin


log = logging.getLogger(__name__)


def client_of(context: AuthzContext) -> OpenFgaClient:
    """What a gate is written with.

    Raises:
        ServiceUnavailableError: Authorization is off, so there is nothing a gate could refuse.
    """
    if (client := decisions.wired(context.settings, context.client)) is None:
        raise ServiceUnavailableError("authorization is not configured on this deployment, so it has no locks")
    return client


async def settle(client: OpenFgaClient, database: Database, project: str, *, by: str, origin: TupleOrigin = "lock") -> list[ClientTuple]:
    """Lay the gate on every warehouse of the project, and open it where each lock the project expects stands.

    It is laid before its switch is written, and opened by taking the switch away. A gate of a project that expects no lock
    is taken away.

    Answers the tuples on the gate that do not belong there, which it leaves.

    Raises:
        ProjectNotFoundError: The project does not exist, or is being deleted.
        ConcurrentModificationError: Another change of the project's locks, or the end of a table, outlasted the wait.
        ServiceUnavailableError: OpenFGA or the database did not answer. The step stays owed.
    """
    async with database.writing() as session:
        held = await project_gates.hold(session, project)
        if held.gate is None:
            return []
        switch = project_gates.switch(held.gate)
        edges = [project_gates.edge(held.gate, warehouse) for warehouse in await project_gates.warehouses_of(session, project)]
        if not held.expects_locks:
            await fga_writes.delete_tuples(client, [switch], actor=by, origin=origin)  # noqa: TID251
            await fga_writes.delete_tuples(client, edges, actor=by, origin=origin)  # noqa: TID251
            await project_gates.settled(session, held)
            return []
        laid = {tup.object async for tup in fga_reads.every_tuple(client, user=locks.lock_object(held.gate), obj="warehouse:")}
        on_it = [tup async for tup in fga_reads.every_tuple(client, obj=locks.lock_object(held.gate))]
        shut = held.gate_shut and bool(await project_gates.missing(session, project, held.expects_locks))
        switched = any(tup.user == switch.user and tup.relation == switch.relation for tup in on_it)
        owed = [edge for edge in edges if edge.object not in laid] + ([switch] if shut and not switched else [])
        await fga_writes.write_in_turn(client, owed, actor=by, origin=origin)  # noqa: TID251
        if not shut and switched:
            await fga_writes.delete_tuples(client, [switch], actor=by, origin=origin)  # noqa: TID251
        if held.gate_shut and not shut:
            await project_gates.settled(session, held)
            audit(AuditAction.LOCK_CHANGE, AuditOutcome.SUCCESS, subject=by, resource=fga_ids.project_object(project), change="open", project=project)
            log.info("project_gate_opened", extra={"project": project})
    return [tup for tup in on_it if tup.user != switch.user or tup.relation != switch.relation]
