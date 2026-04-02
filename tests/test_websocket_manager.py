"""
Direct unit tests for app/websocket/manager.py.

We mock WebSocket objects (AsyncMock) and use a real Redis connection
(against the test Redis DB 1) to exercise the full pub/sub flow.
"""
import asyncio
import json
import os
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")

from app.websocket.manager import ConnectionManager

REDIS_URL = "redis://localhost:6379/1"


def _make_ws() -> AsyncMock:
    """Create a mock WebSocket that records send_text calls."""
    ws = AsyncMock()
    ws.accept = AsyncMock()
    ws.send_text = AsyncMock()
    return ws


@pytest_asyncio.fixture
async def manager():
    """Start a fresh ConnectionManager for each test, shut it down after."""
    mgr = ConnectionManager(REDIS_URL)
    await mgr.startup()
    yield mgr
    await mgr.shutdown()


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

async def test_startup_creates_redis(manager):
    """After startup, internal Redis and pubsub objects are initialised."""
    assert manager._redis is not None
    assert manager._pubsub is not None
    assert manager._listener_task is not None


async def test_shutdown_cancels_listener():
    """shutdown() cancels the background listener task."""
    mgr = ConnectionManager(REDIS_URL)
    await mgr.startup()
    task = mgr._listener_task
    assert not task.done()
    await mgr.shutdown()
    # Allow the event loop to process the cancellation
    await asyncio.sleep(0.05)
    assert task.done()


# ---------------------------------------------------------------------------
# connect / disconnect
# ---------------------------------------------------------------------------

async def test_connect_accepts_and_registers(manager):
    """connect() calls ws.accept() and adds the ws to the topic set."""
    ws = _make_ws()
    topic = f"order_{uuid.uuid4()}"

    await manager.connect(topic, ws)

    ws.accept.assert_awaited_once()
    assert ws in manager._connections[topic]


async def test_disconnect_removes_ws(manager):
    """disconnect() removes the ws from the set and cleans empty topics."""
    ws = _make_ws()
    topic = f"order_{uuid.uuid4()}"

    await manager.connect(topic, ws)
    assert topic in manager._connections

    await manager.disconnect(topic, ws)
    # Empty topic should be removed from the dict
    assert topic not in manager._connections


async def test_disconnect_nonexistent_ws_is_safe(manager):
    """Calling disconnect on a ws that was never connected should not raise."""
    ws = _make_ws()
    topic = f"order_{uuid.uuid4()}"
    # No connect() call first
    await manager.disconnect(topic, ws)  # should not raise


async def test_multiple_clients_same_topic(manager):
    """Multiple WebSockets can subscribe to the same topic."""
    ws1, ws2 = _make_ws(), _make_ws()
    topic = f"order_{uuid.uuid4()}"

    await manager.connect(topic, ws1)
    await manager.connect(topic, ws2)

    assert ws1 in manager._connections[topic]
    assert ws2 in manager._connections[topic]

    await manager.disconnect(topic, ws1)
    # Topic still exists because ws2 is still connected
    assert topic in manager._connections
    assert ws2 in manager._connections[topic]


# ---------------------------------------------------------------------------
# broadcast → Redis publish
# ---------------------------------------------------------------------------

async def test_broadcast_publishes_to_redis(manager):
    """broadcast() publishes the JSON payload to the correct Redis channel."""
    topic = f"order_{uuid.uuid4()}"
    event = {"event": "order.assigned", "order_id": str(uuid.uuid4())}

    # Publish — we verify by subscribing with a separate Redis client
    import redis.asyncio as aioredis
    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    pubsub = r.pubsub()
    channel = f"dispatch:{topic}"
    await pubsub.subscribe(channel)

    await manager.broadcast(topic, event)

    # Drain subscription confirmation + actual message
    received = None
    async for msg in pubsub.listen():
        if msg["type"] == "message":
            received = json.loads(msg["data"])
            break

    await pubsub.unsubscribe(channel)
    await r.aclose()

    assert received == event


async def test_broadcast_without_redis_does_not_raise():
    """broadcast() is a no-op when _redis is None (pre-startup)."""
    mgr = ConnectionManager(REDIS_URL)
    # Never called startup
    await mgr.broadcast("some_topic", {"event": "test"})  # should not raise


# ---------------------------------------------------------------------------
# _listen delivers messages to connected WebSockets
# ---------------------------------------------------------------------------

async def test_listen_delivers_message_to_connected_ws(manager):
    """
    End-to-end: broadcast → Redis → _listen → ws.send_text.
    The _listen task is running in the background after startup().
    """
    topic = f"order_{uuid.uuid4()}"
    ws = _make_ws()
    await manager.connect(topic, ws)

    event = {"event": "order.status_changed", "status": "assigned"}
    await manager.broadcast(topic, event)

    # Give the listener task time to receive from Redis and push to ws
    await asyncio.sleep(0.3)

    ws.send_text.assert_awaited()
    sent_payload = json.loads(ws.send_text.call_args.args[0])
    assert sent_payload == event


async def test_listen_dead_connection_cleaned_up(manager):
    """
    If ws.send_text raises RuntimeError (closed connection), the ws is
    removed from the active set automatically.
    """
    from starlette.websockets import WebSocketDisconnect

    topic = f"order_{uuid.uuid4()}"
    ws = _make_ws()
    ws.send_text.side_effect = WebSocketDisconnect()

    await manager.connect(topic, ws)
    await manager.broadcast(topic, {"event": "ping"})

    # Give listener time to process and clean up
    await asyncio.sleep(0.3)

    assert ws not in manager._connections.get(topic, set())


async def test_listen_skips_non_pmessage_types(manager):
    """
    The _listen loop ignores subscription confirmation messages (type != 'pmessage').
    We verify indirectly: connecting and disconnecting don't cause errors.
    """
    topic = f"order_{uuid.uuid4()}"
    ws = _make_ws()
    await manager.connect(topic, ws)

    # Broadcast nothing — just verify the loop is still alive
    await asyncio.sleep(0.05)
    assert not manager._listener_task.done()
    await manager.disconnect(topic, ws)
