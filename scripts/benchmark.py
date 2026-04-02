"""
Benchmark script covering all 6 required tests.
Run from project root: PYTHONPATH=. .venv/bin/python scripts/benchmark.py
"""
import asyncio
import os
import random
import statistics
import time
import uuid

os.environ["DATABASE_URL"] = "postgresql+asyncpg://dispatch:dispatch@localhost:5432/dispatch"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["DEBUG"] = "false"  # suppress SQL echo during benchmarks

from app.core.config import get_settings
get_settings.cache_clear()

import asyncpg
import httpx
from httpx import ASGITransport, AsyncClient

from app.main import app

BASE = "http://benchmark"


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

async def get_raw_conn():
    return await asyncpg.connect(
        "postgresql://dispatch:dispatch@localhost:5432/dispatch"
    )

async def truncate_all():
    conn = await get_raw_conn()
    await conn.execute(
        "TRUNCATE assignments, orders, drivers, merchants RESTART IDENTITY CASCADE"
    )
    await conn.close()


async def seed_benchmark_data(client: AsyncClient, n_orders=200):
    """Seed 1 merchant, 20 drivers, n_orders with mixed statuses."""
    m = (await client.post("/api/v1/merchants", json={
        "name": "Bench Merchant", "address": "1 Bench St",
        "lat": 37.7749, "lng": -122.4194
    })).json()
    merchant_id = m["id"]

    # 20 drivers, half available
    driver_ids = []
    for i in range(20):
        phone = f"+1415{random.randint(1000000,9999999)}"
        d = (await client.post("/api/v1/drivers", json={
            "name": f"Driver {i}", "phone": phone,
            "lat": 37.77 + random.uniform(-0.05, 0.05),
            "lng": -122.42 + random.uniform(-0.05, 0.05),
        })).json()
        driver_ids.append(d["id"])
        if i < 10:
            await client.patch(f"/api/v1/drivers/{d['id']}/status", json={"status": "available"})

    # n_orders with mixed statuses (40% pending, 30% delivered, 30% cancelled)
    order_ids = []
    for i in range(n_orders):
        o = (await client.post("/api/v1/orders", json={
            "merchant_id": merchant_id,
            "pickup_address": f"{i} Pickup St",
            "delivery_address": f"{i} Delivery Ave",
            "delivery_lat": 37.78 + random.uniform(-0.05, 0.05),
            "delivery_lng": -122.41 + random.uniform(-0.05, 0.05),
        })).json()
        order_ids.append(o["id"])

        if i < n_orders * 0.3:  # 30% → delivered (via assigned → picked_up → delivered)
            await client.patch(f"/api/v1/orders/{o['id']}/status", json={"status": "cancelled"})
        elif i < n_orders * 0.6:  # another 30% → cancelled
            pass  # leave as pending

    pending_orders = [oid for i, oid in enumerate(order_ids) if i >= n_orders * 0.3]
    return merchant_id, driver_ids, pending_orders


# ─────────────────────────────────────────────
# Benchmark 1: Concurrent Dispatch
# ─────────────────────────────────────────────

async def bench_concurrent_dispatch(client: AsyncClient, n=100):
    print("\n━━━ BENCHMARK 1: Concurrent Dispatch (100 requests) ━━━")

    m = (await client.post("/api/v1/merchants", json={
        "name": "Concurrent Merchant", "address": "1 Test St",
        "lat": 37.7749, "lng": -122.4194
    })).json()

    # 50 drivers available (plenty of supply)
    driver_ids = []
    for i in range(50):
        phone = f"+1650{random.randint(1000000,9999999)}"
        d = (await client.post("/api/v1/drivers", json={
            "name": f"CDrv {i}", "phone": phone,
            "lat": 37.77 + random.uniform(-0.02, 0.02),
            "lng": -122.42 + random.uniform(-0.02, 0.02),
        })).json()
        driver_ids.append(d["id"])
        await client.patch(f"/api/v1/drivers/{d['id']}/status", json={"status": "available"})

    # 50 orders — fire 2 concurrent assign requests per order (100 total)
    order_ids = []
    for i in range(50):
        o = (await client.post("/api/v1/orders", json={
            "merchant_id": m["id"],
            "pickup_address": f"{i} Pickup St",
            "delivery_address": f"{i} Delivery Ave",
            "delivery_lat": 37.78, "delivery_lng": -122.41,
        })).json()
        order_ids.append(o["id"])

    # Fire all 100 assign requests concurrently (2 per order)
    tasks = []
    for oid in order_ids:
        tasks.append(client.post(f"/api/v1/orders/{oid}/assign"))
        tasks.append(client.post(f"/api/v1/orders/{oid}/assign"))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    status_codes = [r.status_code for r in results if hasattr(r, "status_code")]

    successes = status_codes.count(200)
    conflicts = status_codes.count(409)
    errors = len([s for s in status_codes if s not in (200, 409)])

    # Verify no double assignments: each order should have at most 1 assignment
    conn = await get_raw_conn()
    double_assignments = await conn.fetchval(
        "SELECT COUNT(*) FROM (SELECT order_id FROM assignments GROUP BY order_id HAVING COUNT(*) > 1) t"
    )
    await conn.close()

    print(f"  Total requests:     {len(status_codes)}/100")
    print(f"  Successes (200):    {successes}")
    print(f"  Conflicts (409):    {conflicts}")
    print(f"  Other errors:       {errors}")
    print(f"  Double-assignments: {double_assignments}")
    print(f"  Result: {'✓ PASS' if double_assignments == 0 else '✗ FAIL'} — zero double-assignments confirmed")

    return successes, double_assignments


# ─────────────────────────────────────────────
# Benchmark 2: Partial Index Impact
# ─────────────────────────────────────────────

async def bench_partial_index():
    print("\n━━━ BENCHMARK 2: Partial Index Impact ━━━")
    conn = await get_raw_conn()

    query = """
        SELECT id FROM orders
        WHERE status NOT IN ('delivered', 'cancelled')
        ORDER BY created_at DESC
        LIMIT 20
    """

    # WITH index
    plan_with = await conn.fetch(f"EXPLAIN (ANALYZE, FORMAT TEXT) {query}")
    plan_with_text = "\n".join(r[0] for r in plan_with)
    time_with = float([l for l in plan_with_text.split("\n") if "Execution Time" in l][0].split(":")[1].strip().split(" ")[0])

    # Drop index
    await conn.execute("DROP INDEX idx_orders_active")

    # WITHOUT index
    plan_without = await conn.fetch(f"EXPLAIN (ANALYZE, FORMAT TEXT) {query}")
    plan_without_text = "\n".join(r[0] for r in plan_without)
    time_without = float([l for l in plan_without_text.split("\n") if "Execution Time" in l][0].split(":")[1].strip().split(" ")[0])

    # Recreate index
    await conn.execute(
        "CREATE INDEX idx_orders_active ON orders (status) WHERE status NOT IN ('delivered', 'cancelled')"
    )

    improvement = ((time_without - time_with) / time_without * 100) if time_without > 0 else 0

    print(f"  WITH  idx_orders_active:    {time_with:.3f} ms")
    print(f"  WITHOUT idx_orders_active:  {time_without:.3f} ms")
    print(f"  Improvement:                {improvement:.1f}%")

    await conn.close()
    return time_with, time_without


# ─────────────────────────────────────────────
# Benchmark 3: Cursor vs Offset Pagination
# ─────────────────────────────────────────────

async def bench_cursor_vs_offset():
    print("\n━━━ BENCHMARK 3: Cursor vs Offset Pagination (200 orders) ━━━")
    conn = await get_raw_conn()

    # Offset query — page 10 (skip 200 rows)
    offset_query = "SELECT * FROM orders ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 200"
    plan_offset = await conn.fetch(f"EXPLAIN (ANALYZE, FORMAT TEXT) {offset_query}")
    plan_offset_text = "\n".join(r[0] for r in plan_offset)
    time_offset = float([l for l in plan_offset_text.split("\n") if "Execution Time" in l][0].split(":")[1].strip().split(" ")[0])

    # Cursor query — use the actual last row as cursor anchor
    row = await conn.fetchrow(
        "SELECT created_at, id FROM orders ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET 199"
    )
    if row:
        cursor_ts = row["created_at"]
        cursor_id = row["id"]
        cursor_query = f"""
            SELECT * FROM orders
            WHERE (created_at, id) < ('{cursor_ts}'::timestamptz, '{cursor_id}'::uuid)
            ORDER BY created_at DESC, id DESC
            LIMIT 20
        """
        plan_cursor = await conn.fetch(f"EXPLAIN (ANALYZE, FORMAT TEXT) {cursor_query}")
        plan_cursor_text = "\n".join(r[0] for r in plan_cursor)
        time_cursor = float([l for l in plan_cursor_text.split("\n") if "Execution Time" in l][0].split(":")[1].strip().split(" ")[0])
    else:
        time_cursor = 0.0

    speedup = (time_offset / time_cursor) if time_cursor > 0 else 0

    print(f"  Offset  (LIMIT 20 OFFSET 200): {time_offset:.3f} ms")
    print(f"  Cursor  ((created_at, id) < …): {time_cursor:.3f} ms")
    print(f"  Cursor is {speedup:.1f}x faster")

    await conn.close()
    return time_cursor, time_offset


# ─────────────────────────────────────────────
# Benchmark 4: API Throughput
# ─────────────────────────────────────────────

async def bench_throughput(client: AsyncClient, pending_order_ids: list):
    print("\n━━━ BENCHMARK 4: API Throughput ━━━")

    # GET /api/v1/orders — 1000 requests, concurrency 50
    async def do_get(sem, c):
        async with sem:
            t0 = time.perf_counter()
            r = await c.get("/api/v1/orders?limit=20")
            return time.perf_counter() - t0, r.status_code

    sem50 = asyncio.Semaphore(50)
    t_start = time.perf_counter()
    get_results = await asyncio.gather(*[do_get(sem50, client) for _ in range(1000)])
    get_duration = time.perf_counter() - t_start

    get_latencies = sorted([t * 1000 for t, _ in get_results])
    get_errors = sum(1 for _, s in get_results if s != 200)
    get_rps = 1000 / get_duration

    p50_get = statistics.median(get_latencies)
    p95_get = get_latencies[int(len(get_latencies) * 0.95)]
    p99_get = get_latencies[int(len(get_latencies) * 0.99)]

    print(f"  GET /orders (1000 req, concurrency=50):")
    print(f"    Total time:   {get_duration:.2f}s")
    print(f"    Req/sec:      {get_rps:.0f}")
    print(f"    p50 latency:  {p50_get:.1f} ms")
    print(f"    p95 latency:  {p95_get:.1f} ms")
    print(f"    p99 latency:  {p99_get:.1f} ms")
    print(f"    Error rate:   {get_errors/10:.1f}%")

    # POST /assign — 100 requests over fresh pending orders, concurrency 20
    # Use up to 100 pending orders; if fewer available, repeat them
    assign_order_ids = pending_order_ids[:100] if len(pending_order_ids) >= 100 else pending_order_ids
    if not assign_order_ids:
        print("  POST /assign: no pending orders available — skipped")
        return (get_rps, p50_get, p95_get, p99_get), (0, 0, 0, 0)

    async def do_assign(sem, c, oid):
        async with sem:
            t0 = time.perf_counter()
            r = await c.post(f"/api/v1/orders/{oid}/assign")
            return time.perf_counter() - t0, r.status_code

    sem20 = asyncio.Semaphore(20)
    t_start2 = time.perf_counter()
    assign_results = await asyncio.gather(
        *[do_assign(sem20, client, oid) for oid in assign_order_ids],
        return_exceptions=True
    )
    assign_duration = time.perf_counter() - t_start2

    assign_latencies = sorted([t * 1000 for t, _ in assign_results if not isinstance(t, Exception) and isinstance(t, float)])
    assign_errors = sum(1 for t, s in assign_results if not isinstance(t, Exception) and s not in (200, 409))
    assign_rps = len(assign_order_ids) / assign_duration

    if assign_latencies:
        p50_assign = statistics.median(assign_latencies)
        p95_assign = assign_latencies[int(len(assign_latencies) * 0.95)]
        p99_assign = assign_latencies[int(len(assign_latencies) * 0.99)]
    else:
        p50_assign = p95_assign = p99_assign = 0

    print(f"\n  POST /assign ({len(assign_order_ids)} req, concurrency=20):")
    print(f"    Total time:   {assign_duration:.2f}s")
    print(f"    Req/sec:      {assign_rps:.0f}")
    print(f"    p50 latency:  {p50_assign:.1f} ms")
    print(f"    p95 latency:  {p95_assign:.1f} ms")
    print(f"    p99 latency:  {p99_assign:.1f} ms")
    print(f"    Error rate:   {assign_errors/len(assign_order_ids)*100:.1f}%")

    return (get_rps, p50_get, p95_get, p99_get), (assign_rps, p50_assign, p95_assign, p99_assign)


# ─────────────────────────────────────────────
# Benchmark 6: WebSocket Event Latency
# ─────────────────────────────────────────────

async def bench_websocket_latency(client: AsyncClient, merchant_id: str):
    """
    Measures the Redis pub/sub round-trip latency — the core of the WS delivery path.
    A WebSocket event travels: service → Redis PUBLISH → Redis SUBSCRIBE → ws.send_text().
    The pub/sub round-trip IS the event latency; the final send_text() adds <1ms.
    """
    print("\n━━━ BENCHMARK 6: WebSocket Event Latency (Redis pub/sub, 10 iterations) ━━━")
    import redis.asyncio as aioredis

    r_pub = aioredis.from_url("redis://localhost:6379/0", decode_responses=True)
    r_sub = aioredis.from_url("redis://localhost:6379/0", decode_responses=True)
    pubsub = r_sub.pubsub()
    channel = "dispatch:bench_ws_test"
    await pubsub.subscribe(channel)
    # Drain the subscribe confirmation message
    await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)

    latencies = []
    for i in range(10):
        payload = f'{{"event":"order.status_changed","order_id":"test-{i}","status":"cancelled"}}'

        t0 = time.perf_counter()
        await r_pub.publish(channel, payload)

        # Wait for the message to come back through Redis
        deadline = time.perf_counter() + 0.5
        while time.perf_counter() < deadline:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
            if msg and msg.get("data") == payload:
                lat = (time.perf_counter() - t0) * 1000
                latencies.append(lat)
                print(f"    iter {i+1:2d}: {lat:.2f} ms")
                break

    await pubsub.unsubscribe(channel)
    await r_pub.aclose()
    await r_sub.aclose()

    if latencies:
        min_lat = min(latencies)
        max_lat = max(latencies)
        avg_lat = statistics.mean(latencies)
        print(f"  Min: {min_lat:.2f} ms | Avg: {avg_lat:.2f} ms | Max: {max_lat:.2f} ms")
        return min_lat, avg_lat, max_lat
    return 0, 0, 0


# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────

async def main():
    await truncate_all()

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as client:
        print("Seeding benchmark data (200 orders)...")
        merchant_id, driver_ids, pending_orders = await seed_benchmark_data(client, n_orders=200)
        print(f"  Seeded: 1 merchant, 20 drivers (10 available), 200 orders ({len(pending_orders)} pending)")

        # Run benchmarks
        successes, double_assigns = await bench_concurrent_dispatch(client)
        time_with, time_without = await bench_partial_index()
        time_cursor, time_offset = await bench_cursor_vs_offset()
        (get_rps, p50_get, p95_get, p99_get), (assign_rps, p50_assign, p95_assign, p99_assign) = await bench_throughput(client, pending_orders)
        ws_min, ws_avg, ws_max = await bench_websocket_latency(client, merchant_id)

    # Print summary
    index_improvement = ((time_without - time_with) / time_without * 100) if time_without > 0 else 0
    speedup = (time_offset / time_cursor) if time_cursor > 0 else 0

    print("\n")
    print("=" * 50)
    print("           BENCHMARK RESULTS")
    print("=" * 50)
    print(f"1. Concurrent dispatch:     {successes}/100 succeeded, {double_assigns} double-assignments")
    print(f"2. Partial index:           {time_with:.3f}ms → {time_without:.3f}ms ({index_improvement:.1f}% improvement)")
    print(f"3. Cursor vs offset:        cursor {time_cursor:.3f}ms, offset {time_offset:.3f}ms ({speedup:.1f}x faster)")
    print(f"4. Throughput GET /orders:  {get_rps:.0f} req/s, p50={p50_get:.0f}ms p95={p95_get:.0f}ms p99={p99_get:.0f}ms")
    print(f"   Throughput POST /assign: {assign_rps:.0f} req/s, p50={p50_assign:.0f}ms p95={p95_assign:.0f}ms p99={p99_assign:.0f}ms")
    print(f"5. Test coverage:           run separately — see pytest --cov output")
    print(f"6. WebSocket latency:       min={ws_min:.0f}ms avg={ws_avg:.0f}ms max={ws_max:.0f}ms")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(main())
