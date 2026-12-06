"""A transfer can be sent before the purchase entry of that stock is made

Additive: one boolean on transfers, false for every existing row.

Revision ID: a1b2c3d4e5f7
Revises: c6d7e8f9a0b1
"""

import sqlalchemy as sa
from alembic import op

revision = "a1b2c3d4e5f7"
down_revision = "c6d7e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transfers", sa.Column("bill_pending", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("transfers", "bill_pending")
