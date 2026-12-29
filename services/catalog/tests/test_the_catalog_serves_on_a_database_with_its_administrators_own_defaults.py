"""The catalog serves the same on a database whose administrator chose another locale and other formats."""

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import ARRAY, Interval, Text, func, literal
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tests import seeding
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


def test_a_search_finds_a_person_and_a_table_in_any_case(
    administered: tuple[Any, ControlEmitterDouble],  # noqa: ANN401 — the conftest's GovernedCatalog
    catalog_database: PostgresDatabase,
) -> None:
    """Under the locale `C` the database's own `lower` folds ASCII only."""
    catalog, _ = administered
    assert catalog.client.get("/management/v1/me", headers=catalog.bearer("orjan", name="Örjan Åberg")).status_code == 200
    table = str(uuid.uuid4())
    seeding.put_table(catalog_database.url, table, name="acme$raw$Årsbok", location="s3://acme/arsbok.lance")
    catalog.store.write((catalog.person("root"), "owner", f"table:{table}"))

    people = catalog.client.post("/management/v1/principals/search", json={"search": "ÖRJAN åberg"}, headers=catalog.bearer("root"))
    tables = catalog.client.get("/management/v1/tables", params={"q": "årsBOK"}, headers=catalog.bearer("root"))

    assert (people.status_code, tables.status_code) == (200, 200), (people.text, tables.text)
    found = ([person["principal"] for person in people.json()["principals"]], [each["name"] for each in tables.json()["tables"]])
    assert found == (["dex~orjan"], ["acme$raw$Årsbok"])
