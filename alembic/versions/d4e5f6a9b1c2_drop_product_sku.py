"""Products no longer have a SKU: the item code is the one code staff use

Revision ID: d4e5f6a9b1c2
Revises: c3d4e5f6a9b1
"""

from alembic import op

revision = "d4e5f6a9b1c2"
down_revision = "c3d4e5f6a9b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table products drop column if exists sku")
    # every product goes to the tills again, without it
    op.execute("update products set revision = nextval('global_revision_seq'), updated_at = now()")


def downgrade() -> None:
    op.execute("alter table products add column if not exists sku varchar")
    op.execute("update products set sku = item_code::text where sku is null")
    op.execute("alter table products alter column sku set not null")
    op.execute("create unique index if not exists products_sku_key on products (sku)")
