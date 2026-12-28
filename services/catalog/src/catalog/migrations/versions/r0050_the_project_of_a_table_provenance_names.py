"""The project each table provenance names was in, so that its administrators can be told its name once it has ended.

A table that stands or lies in the trash takes the project of its warehouse. One whose row is gone, or that owes a step, keeps
none: its warehouse can be deleted, and the id taken by another project. The previous image writes the table without the
columns, so there is no floor, and a row it writes takes its project at the next commit that names the table.

Filling the columns blocks every read and write of the table, for 0.3 s with 100,000 rows.

Revision ID: 0050
"""

import sqlalchemy as sa
from alembic import op

from lakehouse.database import SCHEMA


revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("provenance_tables", sa.Column("project", sa.Text(collation="C"), nullable=True), schema=SCHEMA)
    op.add_column("provenance_tables", sa.Column("project_created_at", sa.DateTime(timezone=True), nullable=True), schema=SCHEMA)
    op.execute(
        f"UPDATE {SCHEMA}.provenance_tables t SET project = p.id, project_created_at = p.created_at"  # noqa: S608 — the schema's own name, a constant
        f" FROM {SCHEMA}.governed_objects o, {SCHEMA}.warehouses w, {SCHEMA}.projects p"
        " WHERE o.object_uuid = t.table_uuid AND o.owed_step IS NULL AND w.id = split_part(o.name, '$', 1) AND p.id = w.project"
    )


def downgrade() -> None:
    raise NotImplementedError("the catalog's database schema has no down migrations: a release moves it forward only")
