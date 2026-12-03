"""Databases as part of a system (databases.system_id) and their components.

Revision ID: 0017
Revises: 0016

No other table refers to "databases", so batch mode may rebuild it to add the foreign key.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("databases") as batch_op:
        batch_op.add_column(sa.Column("system_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("components", sa.Text(), nullable=True))
        batch_op.create_index("ix_databases_system_id", ["system_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_databases_system_id_systems", "systems", ["system_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    raise NotImplementedError("Migrations only go forward; restore the backup copy instead.")
