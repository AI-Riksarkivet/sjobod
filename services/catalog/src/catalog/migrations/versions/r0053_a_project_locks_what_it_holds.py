"""A label may be a lock, and a lock has places, people it lets in, accounts for upkeep and managers.

`locked` is part of the key a label, a place and a holder name their definition by. So no lock is ever attached as a label,
and nothing is placed or held for a label that is not a lock.

A project may name the locks it expects. Its gate is the lock, without a definition, that refuses everybody until they stand.
Nothing shuts it, and no lock is placed, over a table whose relations are being deleted. Its row keeps that mark after the
step that set it was given up, until a later one ends the table.

The previous image would attach, rename or delete a lock as it does any label, so it is not served.

Revision ID: 0053
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

from catalog.core.schema import grant
from lakehouse.database import SCHEMA


revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None

serves_from = "0053"

_DEFINITION = ["definition", "project", "locked"]
_DEFINED_AS = [f"{SCHEMA}.label_definitions.{column}" for column in ("id", "project", "locked")]


def upgrade() -> None:
    op.add_column("label_definitions", sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.false()), schema=SCHEMA)
    op.add_column("label_definitions", sa.Column("managed_by", sa.Text, nullable=True), schema=SCHEMA)
    op.create_check_constraint(
        "label_definitions_lock", "label_definitions", "NOT locked OR (kind = 'marker' AND scope @> ARRAY['namespace', 'table']::text[])", schema=SCHEMA
    )
    op.create_check_constraint("label_definitions_managed_by", "label_definitions", "managed_by = 'git'", schema=SCHEMA)
    op.add_column("label_definitions", sa.Column("declared_places", ARRAY(sa.Text(collation="C")), nullable=False, server_default="{}"), schema=SCHEMA)
    op.create_check_constraint(
        "label_definitions_declared_places", "label_definitions", "managed_by IS NOT NULL OR cardinality(declared_places) = 0", schema=SCHEMA
    )
    op.create_unique_constraint("label_definitions_by_lock", "label_definitions", ["id", "project", "locked"], schema=SCHEMA)

    op.add_column("labels", sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.false()), schema=SCHEMA)
    op.create_check_constraint("labels_no_lock", "labels", "NOT locked", schema=SCHEMA)
    op.drop_constraint("labels_definition", "labels", type_="foreignkey", schema=SCHEMA)
    op.create_foreign_key(
        "labels_definition",
        "labels",
        "label_definitions",
        _DEFINITION,
        ["id", "project", "locked"],
        ondelete="CASCADE",
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.drop_constraint("label_definitions_of_project", "label_definitions", type_="unique", schema=SCHEMA)

    _create_places()
    _create_holders()
    _add_gates()
    _keep_the_mark_of_an_end()


def _add_gates() -> None:
    op.add_column("projects", sa.Column("expects_locks", ARRAY(sa.Text(collation="C")), nullable=False, server_default="{}"), schema=SCHEMA)
    op.add_column("projects", sa.Column("gate", sa.Uuid, nullable=True), schema=SCHEMA)
    op.add_column("projects", sa.Column("gate_shut", sa.Boolean, nullable=False, server_default=sa.false()), schema=SCHEMA)
    op.create_check_constraint("projects_gate", "projects", "gate IS NOT NULL OR (cardinality(expects_locks) = 0 AND NOT gate_shut)", schema=SCHEMA)


def _keep_the_mark_of_an_end() -> None:
    op.drop_constraint("governed_objects_owed_detail", "governed_objects", type_="check", schema=SCHEMA)
    op.create_check_constraint(
        "governed_objects_owed_detail",
        "governed_objects",
        """owed_detail IS NULL OR (jsonb_typeof(owed_detail) = 'object' AND (owed_step IS NOT NULL OR owed_detail = '{"revoking": true}'))""",
        schema=SCHEMA,
    )


def _create_places() -> None:
    op.create_table(
        "lock_places",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("definition", sa.Uuid, nullable=True),
        sa.Column("project", sa.Text(collation="C"), nullable=True),
        sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("warehouse", sa.Text(collation="C"), nullable=False),
        sa.Column("namespace", sa.Text(collation="C"), nullable=True),
        sa.Column("table_uuid", sa.Uuid, nullable=True),
        sa.Column("location", sa.Text(collation="C"), nullable=True),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("changed_by", sa.Text, nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.Column("managed_by", sa.Text, nullable=True),
        sa.CheckConstraint("locked", name="lock_places_locked"),
        sa.CheckConstraint("state IN ('locking', 'locked', 'unlocking')", name="lock_places_state"),
        sa.CheckConstraint("managed_by = 'git'", name="lock_places_managed_by"),
        sa.CheckConstraint("num_nonnulls(namespace, table_uuid, location) = 1", name="lock_places_one_object"),
        sa.CheckConstraint("location IS NULL OR state <> 'locking'", name="lock_places_location_owes_no_edge"),
        sa.CheckConstraint("starts_with(namespace, warehouse || '$') AND length(namespace) > length(warehouse) + 1", name="lock_places_in_its_warehouse"),
        sa.CheckConstraint("(definition IS NULL) = (project IS NULL)", name="lock_places_definition_of_a_project"),
        sa.CheckConstraint("definition IS NOT NULL OR (location IS NOT NULL AND state = 'locked')", name="lock_places_only_files_outlast_the_lock"),
        # No cascade: a definition and its project stay while the lock lies somewhere. The warehouse has no key, since files
        # stay locked when it is deleted and its bucket is kept.
        sa.ForeignKeyConstraint(_DEFINITION, _DEFINED_AS, name="lock_places_definition"),
        sa.ForeignKeyConstraint(["table_uuid"], [f"{SCHEMA}.governed_objects.object_uuid"], name="lock_places_table", ondelete="CASCADE"),
        sa.UniqueConstraint("definition", "namespace", name="lock_places_namespace_once"),
        sa.UniqueConstraint("definition", "table_uuid", name="lock_places_table_once"),
        sa.UniqueConstraint("location", "definition", name="lock_places_location_once"),
        schema=SCHEMA,
    )
    op.create_index("lock_places_by_warehouse", "lock_places", ["warehouse"], schema=SCHEMA)
    op.create_index("lock_places_by_table", "lock_places", ["table_uuid"], schema=SCHEMA, postgresql_where=sa.text("table_uuid IS NOT NULL"))
    op.create_index("lock_places_unsettled", "lock_places", ["changed_at"], schema=SCHEMA, postgresql_where=sa.text("state <> 'locked'"))
    grant("SELECT, INSERT, UPDATE, DELETE", "lock_places", to="catalog")


def _create_holders() -> None:
    op.create_table(
        "lock_holders",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("project", sa.Text(collation="C"), nullable=False),
        sa.Column("definition", sa.Uuid, nullable=True),
        sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("principal", sa.Text(collation="C"), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("changed_by", sa.Text, nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.Column("managed_by", sa.Text, nullable=True),
        sa.CheckConstraint("locked", name="lock_holders_locked"),
        sa.CheckConstraint("role IN ('manager', 'cleared', 'upkeep')", name="lock_holders_role"),
        sa.CheckConstraint("state IN ('adding', 'held', 'removing')", name="lock_holders_state"),
        sa.CheckConstraint("managed_by = 'git'", name="lock_holders_managed_by"),
        sa.CheckConstraint("(role = 'manager') = (definition IS NULL)", name="lock_holders_manager_of_all"),
        sa.CheckConstraint("ends_at IS NULL OR role = 'cleared'", name="lock_holders_ending"),
        sa.ForeignKeyConstraint(["project"], [f"{SCHEMA}.projects.id"], name="lock_holders_project", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(_DEFINITION, _DEFINED_AS, name="lock_holders_definition", ondelete="CASCADE"),
        sa.UniqueConstraint("project", "definition", "role", "principal", name="lock_holders_once", postgresql_nulls_not_distinct=True),
        schema=SCHEMA,
    )
    op.create_index("lock_holders_by_principal", "lock_holders", ["principal"], schema=SCHEMA)
    op.create_index("lock_holders_unsettled", "lock_holders", ["changed_at"], schema=SCHEMA, postgresql_where=sa.text("state <> 'held'"))
    op.create_index("lock_holders_ending", "lock_holders", ["ends_at"], schema=SCHEMA, postgresql_where=sa.text("ends_at IS NOT NULL"))
    grant("SELECT, INSERT, UPDATE, DELETE", "lock_holders", to="catalog")


def downgrade() -> None:
    raise NotImplementedError("the catalog's database schema has no down migrations: a release moves it forward only")
