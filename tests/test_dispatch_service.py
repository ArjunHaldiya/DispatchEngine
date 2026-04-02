"""
Direct service-layer tests for dispatch_service.py.

These call assign_driver() with a real AsyncSession rather than through the
HTTP layer. Coverage tools reliably instrument code executed in-process this
way, whereas calls through ASGI transport are often missed.
"""
import os
import uuid
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://dispatch:dispatch@localhost:5432/dispatch_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")

from fastapi import HTTPException

from app.db.session import AsyncSessionLocal
from app.models.driver import Driver, DriverStatus
from app.models.merchant import Merchant
from app.models.order import Order, OrderStatus
from app.services.dispatch_service import (
    assign_driver,
    haversine_km,
    estimate_eta_minutes,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _make_merchant(db, lat=37.7749, lng=-122.4194) -> Merchant:
    m = Merchant(name="Merchant", address="1 Main St", lat=lat, lng=lng)
    db.add(m)
    await db.flush()
    await db.refresh(m)
    return m


async def _make_driver(db, lat=37.7750, lng=-122.4180, status=DriverStatus.available) -> Driver:
    d = Driver(
        name="Test Driver",
        phone=f"+1555{uuid.uuid4().int % 10000000:07d}",
        status=status,
        lat=lat,
        lng=lng,
    )
    db.add(d)
    await db.flush()
    await db.refresh(d)
    return d


async def _make_order(db, merchant_id) -> Order:
    o = Order(
        merchant_id=merchant_id,
        pickup_address="1 Main St",
        delivery_address="2 Oak Ave",
        delivery_lat=37.7800,
        delivery_lng=-122.4150,
        status=OrderStatus.pending,
    )
    db.add(o)
    await db.flush()
    await db.refresh(o)
    return o


# ---------------------------------------------------------------------------
# Pure-function unit tests (no DB needed)
# ---------------------------------------------------------------------------

def test_haversine_same_point():
    """Distance from a point to itself is 0."""
    assert haversine_km(37.7749, -122.4194, 37.7749, -122.4194) == pytest.approx(0.0, abs=1e-9)


def test_haversine_known_distance():
    """SF to LA is roughly 559 km as the crow flies."""
    dist = haversine_km(37.7749, -122.4194, 34.0522, -118.2437)
    assert 540 < dist < 580


def test_estimate_eta_zero_distance():
    """Even with 0 distance, ETA must be at least 1 minute."""
    assert estimate_eta_minutes(0.0) == 1


def test_estimate_eta_known():
    """30 km at 30 km/h → 60 minutes."""
    assert estimate_eta_minutes(30.0) == 60


def test_estimate_eta_custom_speed():
    """60 km at 60 km/h → 60 minutes."""
    assert estimate_eta_minutes(60.0, avg_speed_kmh=60.0) == 60


# ---------------------------------------------------------------------------
# Service integration tests
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db():
    """Provide a real AsyncSession against the test database."""
    async with AsyncSessionLocal() as session:
        yield session
        await session.rollback()


async def test_assign_driver_order_not_found(db):
    """assign_driver raises 404 when the order doesn't exist."""
    with pytest.raises(HTTPException) as exc_info:
        await assign_driver(db, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_assign_driver_order_not_pending(db):
    """assign_driver raises 409 when the order is already assigned."""
    merchant = await _make_merchant(db)
    order = await _make_order(db, merchant.id)
    order.status = OrderStatus.assigned
    await db.flush()

    with pytest.raises(HTTPException) as exc_info:
        await assign_driver(db, order.id)
    assert exc_info.value.status_code == 409
    assert "not pending" in exc_info.value.detail


async def test_assign_driver_no_available_drivers(db):
    """assign_driver raises 409 with no_drivers_available when all drivers are offline."""
    merchant = await _make_merchant(db)
    order = await _make_order(db, merchant.id)

    # Driver exists but is offline (not available)
    await _make_driver(db, status=DriverStatus.offline)

    with pytest.raises(HTTPException) as exc_info:
        await assign_driver(db, order.id)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "no_drivers_available"


async def test_assign_driver_no_drivers_at_all(db):
    """assign_driver raises 409 when there are zero drivers in the system."""
    merchant = await _make_merchant(db)
    order = await _make_order(db, merchant.id)

    with pytest.raises(HTTPException) as exc_info:
        await assign_driver(db, order.id)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "no_drivers_available"


async def test_assign_driver_driver_without_location_skipped(db):
    """Drivers with NULL lat/lng are excluded from dispatch candidates."""
    merchant = await _make_merchant(db)
    order = await _make_order(db, merchant.id)

    # Driver with no location set
    d = Driver(
        name="No Location Driver",
        phone=f"+1555{uuid.uuid4().int % 10000000:07d}",
        status=DriverStatus.available,
        lat=None,
        lng=None,
    )
    db.add(d)
    await db.flush()

    with pytest.raises(HTTPException) as exc_info:
        await assign_driver(db, order.id)
    assert exc_info.value.status_code == 409


async def test_assign_driver_success(db):
    """Successful assignment returns expected fields and updates driver status."""
    merchant = await _make_merchant(db)
    driver = await _make_driver(db)
    order = await _make_order(db, merchant.id)

    result = await assign_driver(db, order.id)

    assert result["order_id"] == order.id
    assert result["driver_id"] == driver.id
    assert result["driver_name"] == driver.name
    assert result["eta_minutes"] >= 1
    assert result["distance_km"] >= 0.0

    # Driver should now be en_route
    await db.refresh(driver)
    assert driver.status == DriverStatus.en_route

    # Order should now be assigned
    await db.refresh(order)
    assert order.status == OrderStatus.assigned


async def test_assign_driver_picks_closest(db):
    """Dispatch selects the closest available driver by Haversine distance."""
    merchant = await _make_merchant(db, lat=37.7749, lng=-122.4194)

    # Nearby driver — ~0.1 km from merchant
    near_driver = await _make_driver(db, lat=37.7750, lng=-122.4193)
    # Far driver — ~5 km away
    far_driver = await _make_driver(db, lat=37.8200, lng=-122.4194)

    order = await _make_order(db, merchant.id)
    result = await assign_driver(db, order.id)

    assert result["driver_id"] == near_driver.id


async def test_assign_driver_broadcasts_websocket_event(db):
    """When ws_manager is provided, broadcast is called with correct event data."""
    merchant = await _make_merchant(db)
    driver = await _make_driver(db)
    order = await _make_order(db, merchant.id)

    mock_ws_manager = AsyncMock()
    result = await assign_driver(db, order.id, ws_manager=mock_ws_manager)

    assert mock_ws_manager.broadcast.call_count == 2

    # Check broadcast was called for both order and driver topics
    call_args = [call.args[0] for call in mock_ws_manager.broadcast.call_args_list]
    assert f"order_{order.id}" in call_args
    assert f"driver_{driver.id}" in call_args

    # Check event shape
    event = mock_ws_manager.broadcast.call_args_list[0].args[1]
    assert event["event"] == "order.assigned"
    assert event["order_id"] == str(order.id)
    assert event["driver_id"] == str(driver.id)


async def test_assign_driver_no_ws_manager(db):
    """assign_driver works fine when ws_manager is None (no broadcast)."""
    merchant = await _make_merchant(db)
    await _make_driver(db)
    order = await _make_order(db, merchant.id)

    # Should not raise
    result = await assign_driver(db, order.id, ws_manager=None)
    assert "order_id" in result
