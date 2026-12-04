"""Databases that are part of an instance (HANA SYSTEMDB and tenants): databases.instance_id.

Revision ID: 0018
Revises: 0017

No other table refers to "databases", so batch mode may rebuild it to add the foreign key.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("databases") as batch_op:
        batch_op.add_column(sa.Column("instance_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_databases_instance_id", ["instance_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_databases_instance_id_instances",
            "instances",
            ["instance_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    raise NotImplementedError("Migrations only go forward; restore the backup copy instead.")
