"""
Direct service-layer tests for order_service.py and driver_service.py.

Calling service functions with real DB sessions ensures coverage tools
reliably track which branches are exercised.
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
from app.schemas.driver import DriverCreate, DriverLocationUpdate
from app.schemas.order import OrderCreate
from app.services import order_service, driver_service


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db():
    async with AsyncSessionLocal() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def merchant(db) -> Merchant:
    m = Merchant(name="Acme Eats", address="1 Market St", lat=37.7749, lng=-122.4194)
    db.add(m)
    await db.flush()
    await db.refresh(m)
    return m


@pytest_asyncio.fixture
async def pending_order(db, merchant) -> Order:
    data = OrderCreate(
        merchant_id=merchant.id,
        pickup_address="1 Market St",
        delivery_address="2 Oak Ave",
        delivery_lat=37.7800,
        delivery_lng=-122.4150,
    )
    order = await order_service.create_order(db, data)
    return order


@pytest_asyncio.fixture
async def available_driver(db) -> Driver:
    data = DriverCreate(
        name="Fast Driver",
        phone=f"+1555{uuid.uuid4().int % 10000000:07d}",
        lat=37.7750,
        lng=-122.4180,
    )
    driver = await driver_service.create_driver(db, data)
    driver.status = DriverStatus.available
    await db.flush()
    await db.refresh(driver)
    return driver


# ---------------------------------------------------------------------------
# order_service.create_order
# ---------------------------------------------------------------------------

async def test_create_order_success(db, merchant):
    data = OrderCreate(
        merchant_id=merchant.id,
        pickup_address="1 Market St",
        delivery_address="2 Oak Ave",
        delivery_lat=37.7800,
        delivery_lng=-122.4150,
    )
    order = await order_service.create_order(db, data)
    assert order.id is not None
    assert order.status == OrderStatus.pending
    assert order.merchant_id == merchant.id


async def test_create_order_invalid_merchant(db):
    """create_order raises 404 for a non-existent merchant."""
    data = OrderCreate(
        merchant_id=uuid.uuid4(),
        pickup_address="1 Market St",
        delivery_address="2 Oak Ave",
        delivery_lat=37.7800,
        delivery_lng=-122.4150,
    )
    with pytest.raises(HTTPException) as exc_info:
        await order_service.create_order(db, data)
    assert exc_info.value.status_code == 404


# ---------------------------------------------------------------------------
# order_service.get_order
# ---------------------------------------------------------------------------

async def test_get_order_not_found(db):
    with pytest.raises(HTTPException) as exc_info:
        await order_service.get_order(db, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_get_order_success(db, pending_order):
    fetched = await order_service.get_order(db, pending_order.id)
    assert fetched.id == pending_order.id


# ---------------------------------------------------------------------------
# order_service.list_orders
# ---------------------------------------------------------------------------

async def test_list_orders_empty(db):
    page = await order_service.list_orders(db, cursor=None, limit=10, status=None, merchant_id=None)
    assert page.items == []
    assert page.total_count == 0
    assert page.next_cursor is None


async def test_list_orders_status_filter(db, merchant):
    """Only orders matching the status filter are returned."""
    data = OrderCreate(
        merchant_id=merchant.id,
        pickup_address="1 Main",
        delivery_address="2 Oak",
        delivery_lat=37.78,
        delivery_lng=-122.41,
    )
    await order_service.create_order(db, data)

    page = await order_service.list_orders(db, cursor=None, limit=10, status=OrderStatus.pending, merchant_id=None)
    assert page.total_count == 1
    assert page.items[0].status == OrderStatus.pending

    page2 = await order_service.list_orders(db, cursor=None, limit=10, status=OrderStatus.assigned, merchant_id=None)
    assert page2.total_count == 0


async def test_list_orders_merchant_filter(db):
    """merchant_id filter returns only that merchant's orders."""
    m1 = Merchant(name="M1", address="A", lat=37.7, lng=-122.4)
    m2 = Merchant(name="M2", address="B", lat=37.8, lng=-122.3)
    db.add_all([m1, m2])
    await db.flush()

    for m in [m1, m2]:
        await order_service.create_order(
            db,
            OrderCreate(
                merchant_id=m.id,
                pickup_address="P",
                delivery_address="D",
                delivery_lat=37.79,
                delivery_lng=-122.41,
            ),
        )

    page = await order_service.list_orders(db, cursor=None, limit=10, status=None, merchant_id=m1.id)
    assert page.total_count == 1
    assert page.items[0].merchant_id == m1.id


async def test_list_orders_cursor_pagination(db, merchant):
    """Cursor pagination returns correct pages with no duplicates."""
    for _ in range(5):
        await order_service.create_order(
            db,
            OrderCreate(
                merchant_id=merchant.id,
                pickup_address="P",
                delivery_address="D",
                delivery_lat=37.79,
                delivery_lng=-122.41,
            ),
        )

    page1 = await order_service.list_orders(db, cursor=None, limit=3, status=None, merchant_id=None)
    assert len(page1.items) == 3
    assert page1.next_cursor is not None
    assert page1.total_count == 5

    page2 = await order_service.list_orders(db, cursor=page1.next_cursor, limit=3, status=None, merchant_id=None)
    assert len(page2.items) == 2
    assert page2.next_cursor is None

    # No duplicate IDs across pages
    ids1 = {o.id for o in page1.items}
    ids2 = {o.id for o in page2.items}
    assert ids1.isdisjoint(ids2)


# ---------------------------------------------------------------------------
# order_service.update_status
# ---------------------------------------------------------------------------

async def test_update_status_valid_transition(db, pending_order):
    """pending → cancelled is a valid transition."""
    updated = await order_service.update_status(db, pending_order.id, OrderStatus.cancelled)
    assert updated.status == OrderStatus.cancelled


async def test_update_status_invalid_transition(db, pending_order):
    """pending → delivered is not a valid transition."""
    with pytest.raises(HTTPException) as exc_info:
        await order_service.update_status(db, pending_order.id, OrderStatus.delivered)
    assert exc_info.value.status_code == 422


async def test_update_status_order_not_found(db):
    with pytest.raises(HTTPException) as exc_info:
        await order_service.update_status(db, uuid.uuid4(), OrderStatus.cancelled)
    assert exc_info.value.status_code == 404


async def test_update_status_broadcasts_ws_event(db, pending_order):
    """update_status calls ws_manager.broadcast with the correct payload."""
    mock_ws = AsyncMock()
    await order_service.update_status(db, pending_order.id, OrderStatus.cancelled, ws_manager=mock_ws)
    mock_ws.broadcast.assert_awaited_once()

    call = mock_ws.broadcast.call_args
    topic = call.args[0]
    event = call.args[1]
    assert topic == f"order_{pending_order.id}"
    assert event["event"] == "order.status_changed"
    assert event["status"] == "cancelled"


async def test_update_status_no_ws_manager(db, pending_order):
    """update_status works fine without a ws_manager (ws_manager=None)."""
    updated = await order_service.update_status(db, pending_order.id, OrderStatus.cancelled, ws_manager=None)
    assert updated.status == OrderStatus.cancelled


# ---------------------------------------------------------------------------
# driver_service — branches not covered by HTTP tests
# ---------------------------------------------------------------------------

async def test_create_driver_success(db):
    data = DriverCreate(name="Alice", phone="+15550000001", lat=37.7, lng=-122.4)
    driver = await driver_service.create_driver(db, data)
    assert driver.id is not None
    assert driver.status == DriverStatus.offline


async def test_get_driver_not_found(db):
    with pytest.raises(HTTPException) as exc_info:
        await driver_service.get_driver(db, uuid.uuid4())
    assert exc_info.value.status_code == 404


async def test_update_location(db, available_driver):
    data = DriverLocationUpdate(lat=38.0, lng=-121.0)
    updated = await driver_service.update_location(db, available_driver.id, data)
    assert updated.lat == pytest.approx(38.0)
    assert updated.lng == pytest.approx(-121.0)


async def test_update_driver_status_invalid_transition(db, available_driver):
    """available → delivered is not a valid driver transition."""
    with pytest.raises(HTTPException) as exc_info:
        # DriverStatus has no 'delivered'; use a nonsensical transition: available → available
        # (same-state transitions are not in VALID_DRIVER_TRANSITIONS)
        await driver_service.update_status(db, available_driver.id, DriverStatus.available)
    assert exc_info.value.status_code == 422


async def test_update_driver_status_valid_transition(db, available_driver):
    """available → en_route is a valid transition."""
    updated = await driver_service.update_status(db, available_driver.id, DriverStatus.en_route)
    assert updated.status == DriverStatus.en_route


async def test_list_drivers_with_status_filter(db):
    """list_drivers returns only drivers matching the status filter."""
    for i in range(3):
        d = Driver(
            name=f"Driver {i}",
            phone=f"+1555000{i:04d}",
            status=DriverStatus.available,
            lat=37.7 + i * 0.01,
            lng=-122.4,
        )
        db.add(d)
    offline = Driver(name="Offline", phone="+15550099", status=DriverStatus.offline, lat=37.8, lng=-122.4)
    db.add(offline)
    await db.flush()

    page = await driver_service.list_drivers(db, cursor=None, limit=10, status_filter=DriverStatus.available)
    assert page.total_count == 3
    assert all(item.status == DriverStatus.available for item in page.items)


async def test_list_drivers_cursor_pagination(db):
    """list_drivers cursor pagination returns correct pages."""
    for i in range(7):
        d = Driver(
            name=f"Driver {i}",
            phone=f"+1555100{i:04d}",
            status=DriverStatus.available,
            lat=37.7,
            lng=-122.4,
        )
        db.add(d)
    await db.flush()

    page1 = await driver_service.list_drivers(db, cursor=None, limit=4, status_filter=None)
    assert len(page1.items) == 4
    assert page1.next_cursor is not None

    page2 = await driver_service.list_drivers(db, cursor=page1.next_cursor, limit=4, status_filter=None)
    assert len(page2.items) == 3
    assert page2.next_cursor is None

    ids1 = {d.id for d in page1.items}
    ids2 = {d.id for d in page2.items}
    assert ids1.isdisjoint(ids2)
