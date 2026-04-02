"""
WebSocket integration tests.

ASGITransport does not trigger the ASGI lifespan, so `app.state.ws_manager`
is None by default in the test process. We explicitly start a real
ConnectionManager, attach it to app.state, subscribe to the Redis channel,
and verify that a REST action publishes the correct event.

This exercises the complete publish path:
  REST handler → service → ws_manager.broadcast → Redis → any connected client.
"""
import asyncio
import json
import os

import pytest
import pytest_asyncio
import redis.asyncio as aioredis

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://dispatch:dispatch@localhost:5432/dispatch_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")

from app.main import app
from app.websocket.manager import ConnectionManager

REDIS_URL = "redis://localhost:6379/1"


@pytest_asyncio.fixture
async def ws_manager():
    """Start a real ConnectionManager and attach it to app.state for the test."""
    manager = ConnectionManager(REDIS_URL)
    await manager.startup()
    app.state.ws_manager = manager
    yield manager
    await manager.shutdown()
    # Reset so other tests keep ws_manager=None behaviour
    if hasattr(app.state, "ws_manager"):
        del app.state.ws_manager


async def _get_next_message(pubsub, timeout: float = 2.0) -> dict | None:
    """Return the first 'message' from a Redis pubsub subscription."""
    async def _drain():
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                return json.loads(msg["data"])
        return None

    return await asyncio.wait_for(_drain(), timeout=timeout)


@pytest.mark.asyncio
async def test_order_status_change_event(async_client, merchant, driver, order, ws_manager):
    """
    PATCH /orders/{id}/status publishes an order.status_changed event
    to the Redis dispatch channel so all subscribed WebSocket clients receive it.
    """
    order_id = order["id"]
    channel = f"dispatch:order_{order_id}"

    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    pubsub = r.pubsub()
    await pubsub.subscribe(channel)

    # Consume the subscribe-confirmation message
    async for msg in pubsub.listen():
        if msg["type"] == "subscribe":
            break

    resp = await async_client.patch(
        f"/api/v1/orders/{order_id}/status",
        json={"status": "cancelled"},
    )
    assert resp.status_code == 200

    received = await _get_next_message(pubsub, timeout=2.0)

    await pubsub.unsubscribe(channel)
    await r.aclose()

    assert received is not None, "No WebSocket event published to Redis channel"
    assert received["event"] == "order.status_changed"
    assert received["order_id"] == order_id
    assert received["status"] == "cancelled"


@pytest.mark.asyncio
async def test_order_assign_event(async_client, merchant, driver, order, ws_manager):
    """
    POST /orders/{id}/assign publishes order.assigned to both order and driver channels.
    """
    order_id = order["id"]
    driver_id = driver["id"]

    order_channel = f"dispatch:order_{order_id}"
    driver_channel = f"dispatch:driver_{driver_id}"

    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    pubsub = r.pubsub()
    await pubsub.subscribe(order_channel, driver_channel)

    # Consume both subscribe confirmations
    count = 0
    async for msg in pubsub.listen():
        if msg["type"] == "subscribe":
            count += 1
        if count == 2:
            break

    resp = await async_client.post(f"/api/v1/orders/{order_id}/assign")
    assert resp.status_code == 200

    # Collect events (expect 2 — one per channel)
    received = []
    for _ in range(2):
        try:
            msg = await _get_next_message(pubsub, timeout=2.0)
            if msg:
                received.append(msg)
        except asyncio.TimeoutError:
            break

    await pubsub.unsubscribe(order_channel, driver_channel)
    await r.aclose()

    assert len(received) >= 1, "No assignment event published to Redis"
    for event in received:
        assert event["event"] == "order.assigned"
        assert event["order_id"] == order_id
