import pytest


@pytest.mark.asyncio
async def test_create_order(async_client, merchant):
    resp = await async_client.post("/api/v1/orders", json={
        "merchant_id": merchant["id"],
        "pickup_address": "123 Main St",
        "delivery_address": "456 Oak Ave",
        "delivery_lat": 37.78,
        "delivery_lng": -122.41,
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["merchant_id"] == merchant["id"]
    assert "id" in data
    assert "created_at" in data


@pytest.mark.asyncio
async def test_get_order(async_client, order):
    resp = await async_client.get(f"/api/v1/orders/{order['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == order["id"]


@pytest.mark.asyncio
async def test_get_order_not_found(async_client):
    resp = await async_client.get("/api/v1/orders/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_cursor_pagination(async_client, merchant):
    # Create 5 orders
    for i in range(5):
        await async_client.post("/api/v1/orders", json={
            "merchant_id": merchant["id"],
            "pickup_address": f"{i} Main St",
            "delivery_address": f"{i} Oak Ave",
            "delivery_lat": 37.78,
            "delivery_lng": -122.41,
        })

    # Fetch page 1 (limit=3)
    resp = await async_client.get("/api/v1/orders?limit=3")
    assert resp.status_code == 200
    page1 = resp.json()
    assert len(page1["items"]) == 3
    assert page1["next_cursor"] is not None

    # Fetch page 2 using cursor
    resp2 = await async_client.get(f"/api/v1/orders?limit=3&cursor={page1['next_cursor']}")
    assert resp2.status_code == 200
    page2 = resp2.json()
    assert len(page2["items"]) >= 1

    # No duplicates
    ids1 = {o["id"] for o in page1["items"]}
    ids2 = {o["id"] for o in page2["items"]}
    assert ids1.isdisjoint(ids2)


@pytest.mark.asyncio
async def test_invalid_status_transition(async_client, order):
    # pending → delivered is not a valid transition
    resp = await async_client.patch(
        f"/api/v1/orders/{order['id']}/status",
        json={"status": "delivered"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_cancel_order(async_client, order):
    resp = await async_client.delete(f"/api/v1/orders/{order['id']}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"

    # Verify it's still in the DB (soft delete)
    get_resp = await async_client.get(f"/api/v1/orders/{order['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "cancelled"
