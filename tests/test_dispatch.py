"""
These tests verify the core dispatch algorithm, especially concurrent safety.

The concurrent test (test_concurrent_assignment) is the most important:
- It fires two simultaneous assign requests for the same order using asyncio.gather
- Exactly one should succeed (200) and one should fail (409)
- This PROVES that FOR UPDATE SKIP LOCKED prevents double-assignment
"""
import asyncio
import uuid

import pytest


@pytest.mark.asyncio
async def test_assign_driver(async_client, merchant, driver, order):
    resp = await async_client.post(f"/api/v1/orders/{order['id']}/assign")
    assert resp.status_code == 200
    data = resp.json()
    assert data["driver_id"] == driver["id"]
    assert "eta_minutes" in data

    # Driver should now be en_route
    driver_resp = await async_client.get(f"/api/v1/drivers/{driver['id']}")
    assert driver_resp.json()["status"] == "en_route"

    # Order should be assigned
    order_resp = await async_client.get(f"/api/v1/orders/{order['id']}")
    assert order_resp.json()["status"] == "assigned"
    assert order_resp.json()["assignment"] is not None


@pytest.mark.asyncio
async def test_assign_no_drivers(async_client, merchant, order):
    # No drivers created — should 409
    resp = await async_client.post(f"/api/v1/orders/{order['id']}/assign")
    assert resp.status_code == 409
    assert "no_drivers_available" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_assign_already_assigned_order(async_client, merchant, driver, order):
    # First assign succeeds
    resp1 = await async_client.post(f"/api/v1/orders/{order['id']}/assign")
    assert resp1.status_code == 200

    # Second assign on same order should 409
    resp2 = await async_client.post(f"/api/v1/orders/{order['id']}/assign")
    assert resp2.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_assignment(async_client, merchant):
    """
    The critical concurrency test.

    Two requests arrive simultaneously for the same order.
    FOR UPDATE SKIP LOCKED ensures only one succeeds — the other
    either can't lock a driver or finds the order already assigned.
    """
    # Create one driver
    driver_resp = await async_client.post("/api/v1/drivers", json={
        "name": "Concurrent Driver",
        "phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
        "lat": 37.775,
        "lng": -122.419,
    })
    driver_id = driver_resp.json()["id"]
    await async_client.patch(
        f"/api/v1/drivers/{driver_id}/status",
        json={"status": "available"},
    )

    # Create one order
    order_resp = await async_client.post("/api/v1/orders", json={
        "merchant_id": merchant["id"],
        "pickup_address": "123 Main St",
        "delivery_address": "789 Elm St",
        "delivery_lat": 37.785,
        "delivery_lng": -122.410,
    })
    order_id = order_resp.json()["id"]

    # Fire two assign requests simultaneously
    results = await asyncio.gather(
        async_client.post(f"/api/v1/orders/{order_id}/assign"),
        async_client.post(f"/api/v1/orders/{order_id}/assign"),
        return_exceptions=True,
    )

    status_codes = sorted([r.status_code for r in results if hasattr(r, "status_code")])

    # Exactly one 200 and one 409
    assert 200 in status_codes, f"Expected one success, got: {status_codes}"
    assert 409 in status_codes, f"Expected one failure, got: {status_codes}"
    assert len(status_codes) == 2
