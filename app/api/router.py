from fastapi import APIRouter

from app.api.routes import drivers, merchants, orders

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(orders.router)
api_router.include_router(drivers.router)
api_router.include_router(merchants.router)
