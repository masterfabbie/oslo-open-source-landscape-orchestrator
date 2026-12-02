"""Name of the operating system of a host from /etc/os-release (oslo_version).

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hosts", sa.Column("os_pretty_name", sa.String(length=255), nullable=True))


def downgrade() -> None:
    raise NotImplementedError("Migrations only go forward; restore the backup copy instead.")
