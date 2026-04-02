import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.driver import DriverStatus
from app.schemas.common import CursorPage
from app.schemas.driver import (
    DriverCreate,
    DriverLocationUpdate,
    DriverResponse,
    DriverStatusUpdate,
)
from app.services import driver_service

router = APIRouter(prefix="/drivers", tags=["drivers"])


@router.post("", response_model=DriverResponse, status_code=201)
async def create_driver(data: DriverCreate, db: AsyncSession = Depends(get_db)):
    driver = await driver_service.create_driver(db, data)
    return driver


@router.get("", response_model=CursorPage[DriverResponse])
async def list_drivers(
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    status: DriverStatus | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await driver_service.list_drivers(db, cursor, limit, status)


@router.get("/{driver_id}", response_model=DriverResponse)
async def get_driver(driver_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await driver_service.get_driver(db, driver_id)


@router.patch("/{driver_id}/location", response_model=DriverResponse)
async def update_driver_location(
    driver_id: uuid.UUID,
    data: DriverLocationUpdate,
    db: AsyncSession = Depends(get_db),
):
    return await driver_service.update_location(db, driver_id, data)


@router.patch("/{driver_id}/status", response_model=DriverResponse)
async def update_driver_status(
    driver_id: uuid.UUID,
    data: DriverStatusUpdate,
    db: AsyncSession = Depends(get_db),
):
    return await driver_service.update_status(db, driver_id, data.status)
