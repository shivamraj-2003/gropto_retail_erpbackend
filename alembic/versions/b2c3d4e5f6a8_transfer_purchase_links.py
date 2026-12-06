"""Transfers remember which purchase-bill lines their stock came from

Additive: one column on purchase_items (0 for every existing row) and one new table.

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b2c3d4e5f6a8"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("purchase_items", sa.Column("transferred_qty", sa.Numeric(12, 3), nullable=False, server_default="0"))
    op.create_table(
        "transfer_purchase_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("transfer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("transfers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purchase_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("purchase_items.id"), nullable=False),
        sa.Column("qty", sa.Numeric(12, 3), nullable=False),
    )
    op.create_index("ix_transfer_purchase_links_transfer", "transfer_purchase_links", ["transfer_id"])


def downgrade() -> None:
    op.drop_index("ix_transfer_purchase_links_transfer", table_name="transfer_purchase_links")
    op.drop_table("transfer_purchase_links")
    op.drop_column("purchase_items", "transferred_qty")
