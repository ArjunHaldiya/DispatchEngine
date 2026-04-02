from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.order import OrderStatus
from app.schemas.driver import DriverResponse


class AssignmentResponse(BaseModel):
    id: UUID
    driver_id: UUID
    assigned_at: datetime
    eta_minutes: int | None
    driver: DriverResponse | None = None

    model_config = {"from_attributes": True}


class OrderCreate(BaseModel):
    merchant_id: UUID
    pickup_address: str = Field(..., min_length=1, max_length=500)
    delivery_address: str = Field(..., min_length=1, max_length=500)
    delivery_lat: float = Field(..., ge=-90, le=90)
    delivery_lng: float = Field(..., ge=-180, le=180)


class OrderUpdate(BaseModel):
    pickup_address: str | None = Field(None, min_length=1, max_length=500)
    delivery_address: str | None = Field(None, min_length=1, max_length=500)
    delivery_lat: float | None = Field(None, ge=-90, le=90)
    delivery_lng: float | None = Field(None, ge=-180, le=180)


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


class OrderResponse(BaseModel):
    id: UUID
    merchant_id: UUID
    pickup_address: str
    delivery_address: str
    delivery_lat: float
    delivery_lng: float
    status: OrderStatus
    assignment: AssignmentResponse | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
