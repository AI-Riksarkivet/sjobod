"""The permits people give machine accounts, and the objects each covers.

The checks hold what one row can show: a permit lasts a day at most, ends once and whole, and covers each object once.

An object has no foreign key. A permit keeps what it covered after the object is gone, and a namespace may have no row.

Revision ID: 0051
"""

import sqlalchemy as sa
from alembic import op

from catalog.core.schema import grant
from lakehouse.database import SCHEMA


revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

_PERMITS = "permits"
_OBJECTS = "permit_objects"


def upgrade() -> None:
    op.create_table(
        _PERMITS,
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("person", sa.Text(collation="C"), nullable=False),
        sa.Column("account", sa.Text(collation="C"), nullable=False),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.Text(collation="C"), nullable=True),
        sa.Column("ended_how", sa.Text, nullable=True),
        sa.CheckConstraint("person <> '' AND account <> '' AND person <> account", name="permits_parties"),
        sa.CheckConstraint("ends_at > made_at AND ends_at <= made_at + interval '24 hours'", name="permits_a_day_at_most"),
        sa.CheckConstraint("num_nonnulls(ended_at, ended_by, ended_how) IN (0, 3)", name="permits_ended_whole"),
        sa.CheckConstraint("ended_at <= ends_at", name="permits_ended_in_time"),
        sa.CheckConstraint("ended_how IN ('person', 'administrator', 'offboarding')", name="permits_ended_how"),
        schema=SCHEMA,
    )
    op.create_table(
        _OBJECTS,
        sa.Column("permit", sa.Uuid, sa.ForeignKey(f"{SCHEMA}.{_PERMITS}.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.SmallInteger, nullable=False),
        sa.Column("object_uuid", sa.Uuid, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("rung", sa.Text, nullable=False),
        # The object's name when the permit was made.
        sa.Column("name", sa.Text(collation="C"), nullable=False),
        # A project's id can be given to a new project, so the id alone would show this row to the new one's administrators.
        sa.Column("project", sa.Text(collation="C"), nullable=True),
        sa.Column("project_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("permit", "object_uuid", name="permit_objects_pkey"),
        sa.UniqueConstraint("permit", "position", name="permit_objects_position"),
        sa.CheckConstraint("position BETWEEN 1 AND 20", name="permit_objects_at_most"),
        sa.CheckConstraint("kind IN ('table', 'namespace')", name="permit_objects_kind"),
        sa.CheckConstraint("rung IN ('describer', 'reader', 'writer')", name="permit_objects_rung"),
        sa.CheckConstraint("name <> ''", name="permit_objects_named"),
        sa.CheckConstraint("num_nonnulls(project, project_created_at) IN (0, 2)", name="permit_objects_project"),
        schema=SCHEMA,
    )
    op.create_index("permits_listing", _PERMITS, ["made_at", "id"], schema=SCHEMA)
    op.create_index("permits_by_person", _PERMITS, ["person", "made_at", "id"], schema=SCHEMA)
    # A permit that runs out keeps `ended_at` null, so `ends_at` is what tells the few that stand from months of old ones.
    for party in ("person", "account"):
        op.create_index(f"permits_open_by_{party}", _PERMITS, [party, "ends_at"], schema=SCHEMA, postgresql_where=sa.text("ended_at IS NULL"))
    op.create_index("permit_objects_by_project", _OBJECTS, ["project", "permit"], schema=SCHEMA)
    grant("SELECT, INSERT, DELETE", _PERMITS, to="catalog")
    # Nothing but its ending may change, so no door can lengthen a permit or give it to another account.
    grant("UPDATE (ended_at, ended_by, ended_how)", _PERMITS, to="catalog")
    grant("SELECT, INSERT", _OBJECTS, to="catalog")


def downgrade() -> None:
    raise NotImplementedError("the catalog's database schema has no down migrations: a release moves it forward only")
