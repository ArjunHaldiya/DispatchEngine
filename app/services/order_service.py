import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.assignment import Assignment
from app.models.order import Order, OrderStatus, VALID_ORDER_TRANSITIONS
from app.schemas.common import CursorPage, decode_cursor, encode_cursor
from app.schemas.order import OrderCreate, OrderResponse


async def create_order(db: AsyncSession, data: OrderCreate) -> Order:
    # Verify merchant exists
    from app.models.merchant import Merchant
    result = await db.execute(select(Merchant).where(Merchant.id == data.merchant_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail=f"Merchant {data.merchant_id} not found")

    order = Order(**data.model_dump())
    db.add(order)
    await db.flush()
    await db.refresh(order)
    return order


async def get_order(db: AsyncSession, order_id: uuid.UUID) -> Order:
    """
    Eager-load assignment + driver in a single query using selectinload.
    Without eager loading, accessing order.assignment would trigger a lazy
    load — which fails in async SQLAlchemy (lazy loading requires a sync context).
    """
    result = await db.execute(
        select(Order)
        .options(
            selectinload(Order.assignment).selectinload(Assignment.driver)
        )
        .where(Order.id == order_id)
    )
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    return order


async def list_orders(
    db: AsyncSession,
    cursor: str | None,
    limit: int,
    status: OrderStatus | None,
    merchant_id: uuid.UUID | None,
) -> CursorPage[OrderResponse]:
    query = (
        select(Order)
        .options(
            selectinload(Order.assignment).selectinload(Assignment.driver)
        )
        .order_by(Order.created_at.desc(), Order.id.desc())
    )

    if status:
        query = query.where(Order.status == status)
    if merchant_id:
        query = query.where(Order.merchant_id == merchant_id)
    if cursor:
        cursor_ts, cursor_id = decode_cursor(cursor)
        query = query.where(
            (Order.created_at < cursor_ts)
            | ((Order.created_at == cursor_ts) & (Order.id < cursor_id))
        )

    query = query.limit(limit + 1)
    result = await db.execute(query)
    orders = list(result.scalars().all())

    has_next = len(orders) > limit
    if has_next:
        orders = orders[:limit]

    next_cursor = None
    if has_next and orders:
        last = orders[-1]
        next_cursor = encode_cursor(last.created_at, last.id)

    count_query = select(Order)
    if status:
        count_query = count_query.where(Order.status == status)
    if merchant_id:
        count_query = count_query.where(Order.merchant_id == merchant_id)
    count_result = await db.execute(count_query)
    total = len(count_result.scalars().all())

    return CursorPage(
        items=[OrderResponse.model_validate(o) for o in orders],
        next_cursor=next_cursor,
        total_count=total,
    )


async def update_status(
    db: AsyncSession,
    order_id: uuid.UUID,
    new_status: OrderStatus,
    ws_manager=None,
) -> Order:
    order = await get_order(db, order_id)
    allowed = VALID_ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot transition order from {order.status} to {new_status}. "
                   f"Allowed: {[s.value for s in allowed]}",
        )
    order.status = new_status
    await db.flush()

    # Re-fetch with eager-loaded relationships so serialization works
    order = await get_order(db, order_id)

    # Emit WebSocket event so connected clients know the status changed
    if ws_manager:
        await ws_manager.broadcast(
            f"order_{order_id}",
            {"event": "order.status_changed", "order_id": str(order_id), "status": new_status.value},
        )

    return order
