"""Revision 0050 records the project of each table provenance names whose row stands, read from the row of its warehouse."""

import uuid

import psycopg

from tests.postgres_server import PostgresDatabase, PostgresServer


def test_revision_0050_records_a_project_for_a_table_that_stands_and_none_for_one_that_ended_or_owes_a_step(
    postgres: PostgresServer, postgres_database: PostgresDatabase
) -> None:
    """The estate's own warehouse has no row, so its table gets no project. When each table was last seen does not move."""
    named = {name: uuid.uuid4() for name in ("acme-wh$db$standing", "acme-wh$db$ended", "acme-wh$db$owing", "lance_catalog$db$estate")}
    postgres.database_at(postgres_database, "0049")
    with psycopg.connect(postgres_database.url, autocommit=True) as superuser:
        superuser.execute("INSERT INTO sjobod.projects (id) VALUES ('acme')")
        superuser.execute("INSERT INTO sjobod.warehouses (id, project, bucket) VALUES ('acme-wh', 'acme', 'acme-bucket')")
        with superuser.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO sjobod.provenance_tables (table_uuid, name, seen_at) VALUES (%s, %s, now() - interval '1 day')",
                [(key, name) for name, key in named.items()],
            )
            cursor.executemany(
                "INSERT INTO sjobod.governed_objects (object_uuid, kind, name, claimed_path, catalog_laid_out) VALUES (%s, 'table', %s, %s, true)",
                [(key, name, f"/tables/{key}") for name, key in named.items() if not name.endswith("ended")],
            )
        superuser.execute(
            "UPDATE sjobod.governed_objects SET owed_step = 'deregister', owed_by = 'stopped', owed_since = now() WHERE name = 'acme-wh$db$owing'"
        )

    postgres.migrate_to(postgres_database, "0050")

    with psycopg.connect(postgres_database.url, autocommit=True) as superuser:
        recorded = superuser.execute(
            "SELECT t.name, t.project, t.project_created_at = p.created_at, t.seen_at < p.created_at FROM sjobod.provenance_tables t CROSS JOIN sjobod.projects p"
        ).fetchall()
    assert sorted(recorded) == [
        ("acme-wh$db$ended", None, None, True),
        ("acme-wh$db$owing", None, None, True),
        ("acme-wh$db$standing", "acme", True, True),
        ("lance_catalog$db$estate", None, None, True),
    ]
