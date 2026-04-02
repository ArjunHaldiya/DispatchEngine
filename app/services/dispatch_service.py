import math
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assignment import Assignment
from app.models.driver import Driver, DriverStatus
from app.models.order import Order, OrderStatus
from app.core.logging import logger


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """
    Haversine formula: calculates the great-circle distance between two
    points on a sphere (Earth). Returns kilometers.

    We use this instead of Euclidean distance because (lat, lng) coordinates
    are on a sphere — Euclidean distance gives increasingly wrong results
    farther from the equator.
    """
    R = 6371.0  # Earth radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def estimate_eta_minutes(distance_km: float, avg_speed_kmh: float = 30.0) -> int:
    """Simple ETA estimate based on distance and average city speed."""
    return max(1, round((distance_km / avg_speed_kmh) * 60))


async def assign_driver(
    db: AsyncSession,
    order_id: uuid.UUID,
    ws_manager=None,
) -> dict:
    """
    Core dispatch algorithm:
    1. Verify order is pending
    2. Get all available drivers with locations
    3. Sort by Haversine distance to merchant
    4. Try to lock the closest driver with FOR UPDATE SKIP LOCKED
    5. If locked by another request → try next closest
    6. Complete the assignment atomically
    """
    from app.metrics.instrumentation import (
        orders_assigned_total,
        dispatch_failures_total,
        assignment_duration_seconds,
    )

    # Step 1: Verify order is pending
    order_result = await db.execute(
        select(Order).where(Order.id == order_id)
    )
    order = order_result.scalar_one_or_none()

    if not order:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    if order.status != OrderStatus.pending:
        raise HTTPException(
            status_code=409,
            detail=f"Order {order_id} is not pending (current status: {order.status.value})",
        )

    # Load merchant to get pickup coordinates
    from app.models.merchant import Merchant
    merchant_result = await db.execute(
        select(Merchant).where(Merchant.id == order.merchant_id)
    )
    merchant = merchant_result.scalar_one()

    # Step 2: Fetch all available drivers with locations
    drivers_result = await db.execute(
        select(Driver).where(
            Driver.status == DriverStatus.available,
            Driver.lat.isnot(None),
            Driver.lng.isnot(None),
        )
    )
    available_drivers = list(drivers_result.scalars().all())

    if not available_drivers:
        dispatch_failures_total.inc()
        raise HTTPException(
            status_code=409,
            detail="no_drivers_available",
        )

    # Step 3: Sort by Haversine distance (closest first)
    order_start_time = order.created_at.replace(tzinfo=timezone.utc) if order.created_at.tzinfo is None else order.created_at

    drivers_with_distance = sorted(
        available_drivers,
        key=lambda d: haversine_km(d.lat, d.lng, merchant.lat, merchant.lng),
    )

    # Step 4 & 5: Try to lock each candidate, skip if another request holds the lock
    assigned_driver = None
    distance_km = 0.0

    for candidate in drivers_with_distance:
        # FOR UPDATE SKIP LOCKED:
        # - FOR UPDATE: acquires a row-level lock on the driver row
        # - SKIP LOCKED: if the row is already locked by another transaction,
        #   return no rows (instead of waiting) — we then try the next candidate
        lock_result = await db.execute(
            select(Driver)
            .where(Driver.id == candidate.id, Driver.status == DriverStatus.available)
            .with_for_update(skip_locked=True)
        )
        locked_driver = lock_result.scalar_one_or_none()

        if locked_driver is None:
            logger.info(
                "Driver locked by concurrent request, trying next",
                extra={"driver_id": str(candidate.id)},
            )
            continue

        # Successfully locked — proceed with assignment
        assigned_driver = locked_driver
        distance_km = haversine_km(
            locked_driver.lat, locked_driver.lng, merchant.lat, merchant.lng
        )
        break

    if not assigned_driver:
        dispatch_failures_total.inc()
        raise HTTPException(
            status_code=409,
            detail="no_drivers_available",
        )

    # Step 6: Complete the assignment atomically
    eta = estimate_eta_minutes(distance_km)

    # Update driver status
    assigned_driver.status = DriverStatus.en_route
    await db.flush()

    # Create assignment record
    assignment = Assignment(
        order_id=order_id,
        driver_id=assigned_driver.id,
        assigned_at=datetime.now(timezone.utc),
        eta_minutes=eta,
    )
    db.add(assignment)
    await db.flush()

    # Update order status
    order.status = OrderStatus.assigned
    await db.flush()

    await db.refresh(assigned_driver)
    await db.refresh(assignment)
    await db.refresh(order)

    # Metrics
    orders_assigned_total.inc()
    now = datetime.now(timezone.utc)
    duration = (now - order_start_time).total_seconds()
    assignment_duration_seconds.observe(duration)

    logger.info(
        "Order assigned",
        extra={
            "order_id": str(order_id),
            "driver_id": str(assigned_driver.id),
            "distance_km": round(distance_km, 2),
            "eta_minutes": eta,
        },
    )

    event = {
        "event": "order.assigned",
        "order_id": str(order_id),
        "driver_id": str(assigned_driver.id),
        "driver_name": assigned_driver.name,
        "eta_minutes": eta,
    }

    # Step 6: Broadcast WebSocket event
    if ws_manager:
        await ws_manager.broadcast(f"order_{order_id}", event)
        await ws_manager.broadcast(f"driver_{assigned_driver.id}", event)

    return {
        "order_id": order_id,
        "driver_id": assigned_driver.id,
        "driver_name": assigned_driver.name,
        "eta_minutes": eta,
        "distance_km": round(distance_km, 2),
    }
