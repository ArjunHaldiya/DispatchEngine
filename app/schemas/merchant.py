from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class MerchantCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    address: str = Field(..., min_length=1, max_length=500)
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class MerchantUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    address: str | None = Field(None, min_length=1, max_length=500)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class MerchantResponse(BaseModel):
    id: UUID
    name: str
    address: str
    lat: float
    lng: float
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}  # Allows building from ORM objects
