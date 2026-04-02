"""initial schema

Revision ID: 001
Revises:
Create Date: 2026-03-24

"""
from typing import Sequence, Union

from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TYPE driver_status AS ENUM ('available', 'en_route', 'offline')
    """)
    op.execute("""
        CREATE TYPE order_status AS ENUM ('pending', 'assigned', 'picked_up', 'delivered', 'cancelled')
    """)

    op.execute("""
        CREATE TABLE merchants (
            id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            name        VARCHAR(255) NOT NULL,
            address     VARCHAR(500) NOT NULL,
            lat         FLOAT NOT NULL,
            lng         FLOAT NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE TABLE drivers (
            id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            name        VARCHAR(255) NOT NULL,
            phone       VARCHAR(20) NOT NULL UNIQUE,
            lat         FLOAT,
            lng         FLOAT,
            status      driver_status NOT NULL DEFAULT 'offline',
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX idx_drivers_cursor ON drivers (created_at DESC, id DESC)")
    op.execute("CREATE INDEX idx_drivers_available ON drivers (status) WHERE status = 'available'")

    op.execute("""
        CREATE TABLE orders (
            id               UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            merchant_id      UUID NOT NULL REFERENCES merchants(id) ON DELETE RESTRICT,
            pickup_address   VARCHAR(500) NOT NULL,
            delivery_address VARCHAR(500) NOT NULL,
            delivery_lat     FLOAT NOT NULL,
            delivery_lng     FLOAT NOT NULL,
            status           order_status NOT NULL DEFAULT 'pending',
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX idx_orders_merchant ON orders (merchant_id)")
    op.execute("CREATE INDEX idx_orders_status ON orders (status)")
    op.execute("CREATE INDEX idx_orders_cursor ON orders (created_at DESC, id DESC)")
    op.execute("CREATE INDEX idx_orders_active ON orders (status) WHERE status NOT IN ('delivered', 'cancelled')")

    op.execute("""
        CREATE TABLE assignments (
            id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            order_id    UUID NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
            driver_id   UUID NOT NULL REFERENCES drivers(id) ON DELETE RESTRICT,
            assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            eta_minutes INTEGER
        )
    """)
    op.execute("CREATE INDEX idx_assignments_order ON assignments (order_id)")
    op.execute("CREATE INDEX idx_assignments_driver ON assignments (driver_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS assignments")
    op.execute("DROP TABLE IF EXISTS orders")
    op.execute("DROP TABLE IF EXISTS drivers")
    op.execute("DROP TABLE IF EXISTS merchants")
    op.execute("DROP TYPE IF EXISTS order_status")
    op.execute("DROP TYPE IF EXISTS driver_status")
