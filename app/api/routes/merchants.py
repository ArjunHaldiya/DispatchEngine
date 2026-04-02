import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.merchant import Merchant
from app.schemas.merchant import MerchantCreate, MerchantResponse

router = APIRouter(prefix="/merchants", tags=["merchants"])


@router.post("", response_model=MerchantResponse, status_code=201)
async def create_merchant(data: MerchantCreate, db: AsyncSession = Depends(get_db)):
    merchant = Merchant(**data.model_dump())
    db.add(merchant)
    await db.flush()
    await db.refresh(merchant)
    return merchant


@router.get("", response_model=list[MerchantResponse])
async def list_merchants(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Merchant).order_by(Merchant.created_at.desc()))
    return result.scalars().all()


@router.get("/{merchant_id}", response_model=MerchantResponse)
async def get_merchant(merchant_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Merchant).where(Merchant.id == merchant_id))
    merchant = result.scalar_one_or_none()
    if not merchant:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Merchant {merchant_id} not found")
    return merchant
