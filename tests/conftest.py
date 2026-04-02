import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Set env vars BEFORE importing any app module so Settings() picks them up
os.environ["DATABASE_URL"] = "postgresql+asyncpg://dispatch:dispatch@localhost:5432/dispatch_test"
os.environ["REDIS_URL"] = "redis://localhost:6379/1"

# Must import after env vars are set
from app.core.config import get_settings
get_settings.cache_clear()  # force re-read with new env vars

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(autouse=True)
async def clean_tables():
    """Truncate all data tables before each test for isolation."""
    import asyncpg
    conn = await asyncpg.connect(
        "postgresql://dispatch:dispatch@localhost:5432/dispatch_test"
    )
    await conn.execute(
        "TRUNCATE assignments, orders, drivers, merchants RESTART IDENTITY CASCADE"
    )
    await conn.close()
    yield


@pytest_asyncio.fixture
async def async_client():
    """
    HTTP client wired directly to the FastAPI app.
    Does NOT override get_db — uses real DB connections from the pool.
    This is required for concurrent tests where FOR UPDATE SKIP LOCKED
    needs genuinely separate transactions.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def merchant(async_client):
    resp = await async_client.post("/api/v1/merchants", json={
        "name": "Test Merchant",
        "address": "123 Main St",
        "lat": 37.7749,
        "lng": -122.4194,
    })
    assert resp.status_code == 201
    return resp.json()


@pytest_asyncio.fixture
async def driver(async_client, merchant):
    resp = await async_client.post("/api/v1/drivers", json={
        "name": "Test Driver",
        "phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
        "lat": 37.7750,
        "lng": -122.4180,
    })
    assert resp.status_code == 201
    driver_id = resp.json()["id"]
    await async_client.patch(
        f"/api/v1/drivers/{driver_id}/status",
        json={"status": "available"},
    )
    return resp.json()


@pytest_asyncio.fixture
async def order(async_client, merchant):
    resp = await async_client.post("/api/v1/orders", json={
        "merchant_id": merchant["id"],
        "pickup_address": "123 Main St",
        "delivery_address": "456 Oak Ave",
        "delivery_lat": 37.7800,
        "delivery_lng": -122.4150,
    })
    assert resp.status_code == 201
    return resp.json()
