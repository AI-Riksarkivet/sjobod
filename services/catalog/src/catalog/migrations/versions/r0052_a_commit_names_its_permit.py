"""A commit made under a permit keeps the permit, and the person who gave it, in its author row and its provenance.

`NULL` is a commit made without one, or one the previous image wrote. That image writes both tables without the columns, so
there is no floor.

`commit_authors.originator` holds the person: beside a permit the one who gave it, and alone the one a request claimed.

Revision ID: 0052
"""

import sqlalchemy as sa
from alembic import op

from lakehouse.database import SCHEMA


revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("commit_authors", sa.Column("permit", sa.Uuid, nullable=True), schema=SCHEMA)
    op.create_check_constraint("commit_authors_permit_names_its_person", "commit_authors", "permit IS NULL OR originator IS NOT NULL", schema=SCHEMA)
    op.add_column("provenance", sa.Column("person", sa.Text(collation="C"), nullable=True), schema=SCHEMA)
    op.add_column("provenance", sa.Column("permit", sa.Uuid, nullable=True), schema=SCHEMA)
    op.create_check_constraint("provenance_permit_names_its_person", "provenance", "num_nonnulls(person, permit) IN (0, 2)", schema=SCHEMA)
    # No row holds a person yet, so this only scans the table.
    op.create_index("provenance_by_person", "provenance", ["person", "table_uuid"], schema=SCHEMA, postgresql_where=sa.text("person IS NOT NULL"))


def downgrade() -> None:
    raise NotImplementedError("the catalog's database schema has no down migrations: a release moves it forward only")
