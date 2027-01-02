"""Who may delete a warehouse or a project where a lock lies."""

from lance_namespace import PermissionDeniedError

from catalog.api.authz import decisions, door_gates
from catalog.api.authz.context import AuthzContext
from catalog.api.lock_steps import Settling
from catalog.services.owed_control import CatalogControl
from lakehouse.database import Database


async def released_by(context: AuthzContext, database: Database, control: CatalogControl, *, container: str) -> Settling | None:
    """What the locks in a container being deleted are lifted with, or `None` where the caller may not release them.

    Ask only where a lock lies in it, since a refusal is audited.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    if (client := decisions.wired(context.settings, context.client)) is None:
        return None
    try:
        await door_gates.require_relation(context, relation="can_release_place", obj=container)
    except PermissionDeniedError:
        return None
    return Settling(client=client, database=database, control=control)
