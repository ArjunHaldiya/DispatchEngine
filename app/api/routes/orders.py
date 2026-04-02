import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.order import OrderStatus
from app.schemas.common import CursorPage
from app.schemas.order import OrderCreate, OrderResponse, OrderStatusUpdate
from app.services import order_service, dispatch_service

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=OrderResponse, status_code=201)
async def create_order(
    data: OrderCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    from app.metrics.instrumentation import orders_created_total
    order = await order_service.create_order(db, data)
    orders_created_total.inc()
    # Reload with eager-loaded relationships so Pydantic can serialize assignment
    return await order_service.get_order(db, order.id)


@router.get("", response_model=CursorPage[OrderResponse])
async def list_orders(
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    status: OrderStatus | None = Query(None),
    merchant_id: uuid.UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await order_service.list_orders(db, cursor, limit, status, merchant_id)


@router.get("/{order_id}", response_model=OrderResponse)
async def get_order(order_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await order_service.get_order(db, order_id)


@router.patch("/{order_id}/status", response_model=OrderResponse)
async def update_order_status(
    order_id: uuid.UUID,
    data: OrderStatusUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    # ws_manager is attached to the app state in main.py
    ws_manager = getattr(request.app.state, "ws_manager", None)
    return await order_service.update_status(db, order_id, data.status, ws_manager)


@router.delete("/{order_id}", response_model=OrderResponse)
async def cancel_order(
    order_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Soft-cancel: sets status=cancelled, does NOT delete the row."""
    ws_manager = getattr(request.app.state, "ws_manager", None)
    return await order_service.update_status(
        db, order_id, OrderStatus.cancelled, ws_manager
    )


@router.post("/{order_id}/assign")
async def assign_order(
    order_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger dispatch: find the nearest available driver and assign them.
    Rate limited to 20/min to prevent hammering the dispatch algorithm.
    """
    ws_manager = getattr(request.app.state, "ws_manager", None)
    return await dispatch_service.assign_driver(db, order_id, ws_manager)
