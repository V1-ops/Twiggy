"""Add one cart per user and quantity-constrained cart items."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "2b1047a6c301"
down_revision = "764d7f952060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("carts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("restaurant_id", sa.String(10), sa.ForeignKey("restaurants.id")),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("excluded_allergens", postgresql.JSONB(), nullable=False),
        sa.Column("budget_paise", sa.Integer()),
        sa.Column("budget_is_exclusive", sa.Boolean(), nullable=False))
    op.create_table("cart_items",
        sa.Column("cart_id", sa.String(36), sa.ForeignKey("carts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("dish_id", sa.String(10), sa.ForeignKey("dishes.id"), primary_key=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 20", name="ck_cart_item_quantity"))


def downgrade() -> None:
    op.drop_table("cart_items")
    op.drop_table("carts")
