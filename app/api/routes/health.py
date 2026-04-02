from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db.session import check_db_connection

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    """Liveness probe — just confirms the process is running."""
    return {"status": "ok"}


@router.get("/ready")
async def readiness():
    """
    Readiness probe — checks actual dependencies.
    Kubernetes uses this to decide if the pod should receive traffic.
    Returns 503 if DB or Redis is unreachable.
    """
    db_ok = await check_db_connection()

    try:
        import redis.asyncio as aioredis
        from app.core.config import get_settings
        settings = get_settings()
        r = aioredis.from_url(settings.REDIS_URL)
        await r.ping()
        await r.aclose()
        redis_ok = True
    except Exception:
        redis_ok = False

    if db_ok and redis_ok:
        return {"status": "ready", "db": "ok", "redis": "ok"}

    status_code = 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "not_ready",
            "db": "ok" if db_ok else "unreachable",
            "redis": "ok" if redis_ok else "unreachable",
        },
    )
