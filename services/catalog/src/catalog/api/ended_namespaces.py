"""Put back into the trash a namespace that ended before what was dropped from it.

A lock reaches a trashed table, and the clones that read its files, only through the namespace it was dropped from. No door ends a
namespace while the trash still holds something of it. One that has ended all the same is put back with its uuid, so that locks and
gates find it by its name, and the trash releases it after what was dropped from it.
"""

import logging
import uuid
from collections.abc import Mapping

from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple

from catalog.core.identifiers import parse_identifier
from catalog.services import locks, trashing
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.records import trash


log = logging.getLogger(__name__)

__all__ = ["put_back"]


async def put_back(client: OpenFgaClient, database: Database, *, needed: Mapping[str, str], standing: Mapping[str, str]) -> None:
    """Put back each of the namespaces `needed`, name by uuid, that is not among those `standing`, uuid by name.

    `needed` is read before `standing`: a namespace dropped in between has its row in the trash, which is then left as it is.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. What was put back stays, and a repeated call goes on.
    """
    # By name, so that one is back before those that lie in it.
    for namespace, name in sorted(needed.items(), key=lambda one: one[1]):
        if standing.get(name) == namespace:
            continue
        above: str | None = None
        segments = parse_identifier(name)
        for depth in range(2, len(segments)):
            container = fga_ids.canonical_object_id(segments[:depth])
            above = standing.get(container) or await _found_or_made(client, database, container, above=above)
        await _write(client, database, namespace, name=name, above=above)


async def _found_or_made(client: OpenFgaClient, database: Database, name: str, *, above: str | None) -> str:
    """The uuid of a namespace in the trash that had the name. Where there is none, one is put there under a uuid of its own."""
    async with database.reading() as session:
        trashed = await trash.named(session, name, kind="namespace")
    if (found := next((each.uuid for each in trashed if not each.is_released), None)) is not None:
        return found
    made = str(uuid.uuid4())
    await _write(client, database, made, name=name, above=above)
    return made


async def _write(client: OpenFgaClient, database: Database, namespace: str, *, name: str, above: str | None) -> None:
    container = fga_ids.warehouse_object(parse_identifier(name)[0]) if above is None else fga_ids.namespace_object(above)
    edge = ClientTuple(user=container, relation="parent", object=fga_ids.namespace_object(namespace))
    async with database.writing() as session:
        if not await trashing.put_back(session, namespace, name=name, above=above):
            return
        # Before the commit: a row without its edge would not be found again.
        await fga_writes.write_tuples(client, [edge], actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
    log.warning("ended_namespace_put_back_in_the_trash", extra={"namespace": name, "uuid": namespace})
