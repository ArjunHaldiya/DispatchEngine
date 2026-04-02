import uuid

import pytest


@pytest.mark.asyncio
async def test_create_driver(async_client):
    resp = await async_client.post("/api/v1/drivers", json={
        "name": "Alice Driver",
        "phone": f"+1555{uuid.uuid4().int % 10000000:07d}",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Alice Driver"
    assert data["status"] == "offline"


@pytest.mark.asyncio
async def test_get_driver(async_client, driver):
    resp = await async_client.get(f"/api/v1/drivers/{driver['id']}")
    assert resp.status_code == 200
    assert resp.json()["id"] == driver["id"]


@pytest.mark.asyncio
async def test_update_location(async_client, driver):
    resp = await async_client.patch(
        f"/api/v1/drivers/{driver['id']}/location",
        json={"lat": 37.80, "lng": -122.40},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["lat"] == 37.80
    assert data["lng"] == -122.40


@pytest.mark.asyncio
async def test_update_status(async_client, driver):
    # available → offline
    resp = await async_client.patch(
        f"/api/v1/drivers/{driver['id']}/status",
        json={"status": "offline"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "offline"


@pytest.mark.asyncio
async def test_invalid_status_transition(async_client, driver):
    # available → en_route directly (not via dispatch) is allowed by model,
    # but offline → en_route is not
    resp1 = await async_client.patch(
        f"/api/v1/drivers/{driver['id']}/status",
        json={"status": "offline"},
    )
    assert resp1.status_code == 200

    # offline → en_route: invalid
    resp2 = await async_client.patch(
        f"/api/v1/drivers/{driver['id']}/status",
        json={"status": "en_route"},
    )
    assert resp2.status_code == 422


@pytest.mark.asyncio
async def test_cursor_pagination(async_client):
    """
    Create 25 drivers, fetch page 1 (20), use cursor for page 2 (5).
    Page 2 should have next_cursor=null.
    """
    phone_base = uuid.uuid4().int % 10000000
    created_ids = []
    for i in range(25):
        resp = await async_client.post("/api/v1/drivers", json={
            "name": f"Paginate Driver {i}",
            "phone": f"+155{(phone_base + i) % 10000000:07d}",
        })
        assert resp.status_code == 201
        created_ids.append(resp.json()["id"])

    # Page 1
    resp1 = await async_client.get("/api/v1/drivers?limit=20")
    assert resp1.status_code == 200
    page1 = resp1.json()
    assert len(page1["items"]) == 20
    assert page1["next_cursor"] is not None

    # Page 2
    resp2 = await async_client.get(f"/api/v1/drivers?limit=20&cursor={page1['next_cursor']}")
    assert resp2.status_code == 200
    page2 = resp2.json()
    assert len(page2["items"]) >= 5

    # No duplicates across pages
    ids1 = {d["id"] for d in page1["items"]}
    ids2 = {d["id"] for d in page2["items"]}
    assert ids1.isdisjoint(ids2)
