"""Reads and ages the events a door filed or owes (`sjobod.events_owed`), as the superuser."""

from datetime import timedelta
from typing import Any

import psycopg

from catalog.services import announcement_intents


def age_filings(database_url: str, *, by: timedelta = announcement_intents.LEASE * 2) -> None:
    """Make every intended event `by` older, as a door that stopped that long ago left it; the relay reads the age off the database's clock."""
    aged = by
    with psycopg.connect(database_url, autocommit=True) as superuser:
        superuser.execute("UPDATE sjobod.events_owed SET owed_at = owed_at - %s WHERE state = 'intended'", (aged,))


def left_to_the_relay(database_url: str, action: str) -> list[dict[str, Any]]:
    """Each control event of `action` owed and not sent, oldest first, as `ControlEmitterDouble` seals it: without an envelope."""
    with psycopg.connect(database_url, autocommit=True) as superuser:
        rows = superuser.execute(
            "SELECT body::json FROM sjobod.events_owed WHERE state = 'owed' AND body::json->>'action' = %s ORDER BY seq", (action,)
        ).fetchall()
    return [event for (event,) in rows]


def filed_doors(database_url: str, target: str) -> list[str]:
    """The door of each event still intended on `target`, oldest first."""
    with psycopg.connect(database_url, autocommit=True) as superuser:
        rows = superuser.execute(
            "SELECT evidence->>'door' FROM sjobod.events_owed WHERE state = 'intended' AND evidence->>'target' = %s ORDER BY seq", (target,)
        ).fetchall()
    return [door for (door,) in rows]
