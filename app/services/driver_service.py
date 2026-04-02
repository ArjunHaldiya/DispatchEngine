import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.driver import Driver, DriverStatus, VALID_DRIVER_TRANSITIONS
from app.schemas.common import CursorPage, decode_cursor, encode_cursor
from app.schemas.driver import DriverCreate, DriverLocationUpdate, DriverResponse


async def create_driver(db: AsyncSession, data: DriverCreate) -> Driver:
    driver = Driver(**data.model_dump())
    db.add(driver)
    await db.flush()  # flush to get the DB-assigned id without committing
    await db.refresh(driver)
    return driver


async def get_driver(db: AsyncSession, driver_id: uuid.UUID) -> Driver:
    result = await db.execute(select(Driver).where(Driver.id == driver_id))
    driver = result.scalar_one_or_none()
    if not driver:
        raise HTTPException(status_code=404, detail=f"Driver {driver_id} not found")
    return driver


async def list_drivers(
    db: AsyncSession,
    cursor: str | None,
    limit: int,
    status_filter: DriverStatus | None,
) -> CursorPage[DriverResponse]:
    """
    Cursor pagination using compound (created_at, id) key.

    The WHERE clause `(created_at, id) < (cursor_ts, cursor_id)` is a row-value
    comparison — Postgres can use the compound index to seek directly to the
    right position, making this O(log n) instead of O(n) like offset pagination.
    """
    query = select(Driver).order_by(Driver.created_at.desc(), Driver.id.desc())

    if status_filter:
        query = query.where(Driver.status == status_filter)

    if cursor:
        cursor_ts, cursor_id = decode_cursor(cursor)
        query = query.where(
            (Driver.created_at < cursor_ts)
            | ((Driver.created_at == cursor_ts) & (Driver.id < cursor_id))
        )

    # Fetch one extra to know if there's a next page
    query = query.limit(limit + 1)
    result = await db.execute(query)
    drivers = list(result.scalars().all())

    has_next = len(drivers) > limit
    if has_next:
        drivers = drivers[:limit]

    next_cursor = None
    if has_next and drivers:
        last = drivers[-1]
        next_cursor = encode_cursor(last.created_at, last.id)

    # Total count (unfiltered by cursor, but filtered by status)
    count_query = select(Driver)
    if status_filter:
        count_query = count_query.where(Driver.status == status_filter)
    count_result = await db.execute(count_query)
    total = len(count_result.scalars().all())

    return CursorPage(
        items=[DriverResponse.model_validate(d) for d in drivers],
        next_cursor=next_cursor,
        total_count=total,
    )


async def update_location(
    db: AsyncSession, driver_id: uuid.UUID, data: DriverLocationUpdate
) -> Driver:
    driver = await get_driver(db, driver_id)
    driver.lat = data.lat
    driver.lng = data.lng
    await db.flush()
    await db.refresh(driver)
    return driver


async def update_status(
    db: AsyncSession, driver_id: uuid.UUID, new_status: DriverStatus
) -> Driver:
    driver = await get_driver(db, driver_id)
    allowed = VALID_DRIVER_TRANSITIONS.get(driver.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot transition driver from {driver.status} to {new_status}. "
                   f"Allowed: {[s.value for s in allowed]}",
        )
    driver.status = new_status
    await db.flush()
    await db.refresh(driver)
    return driver
