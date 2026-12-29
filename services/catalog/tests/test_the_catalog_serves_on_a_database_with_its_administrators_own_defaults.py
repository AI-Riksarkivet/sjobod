"""The catalog serves the same on a database whose administrator chose another locale and other formats."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import ARRAY, Interval, Text, func, literal
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.postgres_server import PostgresDatabase, PostgresServer


@pytest.fixture
def postgres_database(postgres: PostgresServer, tmp_path: Path) -> Iterator[PostgresDatabase]:
    database = postgres.create_database_with_other_defaults(tmp_path)
    yield database
    postgres.drop_database(database)


def test_a_value_is_read_as_it_was_written(administered: tuple[Any, ControlEmitterDouble]) -> None:  # noqa: ANN401 — the conftest's GovernedCatalog
    """The driver reads times in the ISO style alone, and lengths of time in Postgres's own."""
    catalog, _ = administered

    written = (timedelta(minutes=14), "日本", ["raw", None])

    async def read(session: AsyncSession) -> tuple[object, ...]:
        length, name, inputs = written
        return tuple((await session.exec(select(func.now(), literal(length, Interval), literal(name, Text), literal(inputs, ARRAY(Text))))).one())

    now, *others = app_of(catalog.client).state.database.read_blocking(read)

    assert isinstance(now, datetime)
    assert tuple(others) == written
