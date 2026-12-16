"""Warehouses keep an address, phone and email

Additive: three nullable columns.

Revision ID: c3d4e5f6a9b1
Revises: b2c3d4e5f6a8
"""

import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a9b1"
down_revision = "b2c3d4e5f6a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for col in ("address", "phone", "email"):
        op.add_column("warehouses", sa.Column(col, sa.String(), nullable=True))


def downgrade() -> None:
    for col in ("email", "phone", "address"):
        op.drop_column("warehouses", col)
