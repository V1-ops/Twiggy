"""Add checkout confirmations and durable order history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "6e813a4d920b"
down_revision = "2b1047a6c301"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("checkout_confirmations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cart_id", sa.String(36), sa.ForeignKey("carts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("cart_version >= 0", name="ck_confirmation_version"),
        sa.CheckConstraint("expires_at > created_at", name="ck_confirmation_expiry"))
    op.create_index("ix_checkout_confirmations_user_id", "checkout_confirmations", ["user_id"])
    op.create_table("orders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("confirmation_id", sa.String(36), sa.ForeignKey("checkout_confirmations.id", ondelete="SET NULL"), unique=True),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("request_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("restaurant_id", sa.String(10), nullable=False),
        sa.Column("delivery_address", postgresql.JSONB(), nullable=False),
        sa.Column("subtotal_paise", sa.Integer(), nullable=False),
        sa.Column("delivery_fee_paise", sa.Integer(), nullable=False),
        sa.Column("other_fees_paise", sa.Integer(), nullable=False),
        sa.Column("total_paise", sa.Integer(), nullable=False),
        sa.Column("estimated_delivery_minutes", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_orders_user_idempotency"),
        sa.CheckConstraint("status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')", name="ck_order_status"),
        sa.CheckConstraint("subtotal_paise >= 0 AND delivery_fee_paise >= 0 AND other_fees_paise >= 0 AND total_paise = subtotal_paise + delivery_fee_paise + other_fees_paise", name="ck_order_totals"),
        sa.CheckConstraint("estimated_delivery_minutes >= 0", name="ck_order_eta"))
    op.create_index("ix_orders_user_id", "orders", ["user_id"])
    op.create_table("order_items",
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("dish_id", sa.String(10), primary_key=True),
        sa.Column("dish_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("line_total_paise", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 20", name="ck_order_item_quantity"),
        sa.CheckConstraint("unit_price_paise >= 0 AND line_total_paise = unit_price_paise * quantity", name="ck_order_item_total"))
    op.create_table("order_status_events",
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("sequence >= 0", name="ck_order_event_sequence"),
        sa.CheckConstraint("status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')", name="ck_order_event_status"))


def downgrade() -> None:
    op.drop_table("order_status_events")
    op.drop_table("order_items")
    op.drop_index("ix_orders_user_id", table_name="orders")
    op.drop_table("orders")
    op.drop_index("ix_checkout_confirmations_user_id", table_name="checkout_confirmations")
    op.drop_table("checkout_confirmations")
