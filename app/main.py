import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from starlette.websockets import WebSocketDisconnect

from app.api.router import api_router
from app.api.routes.health import router as health_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import logger, request_id_var
from app.websocket.manager import ConnectionManager

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan: code before `yield` runs on startup, after `yield` on shutdown.
    We use this to start the Redis pub/sub listener and clean it up gracefully.
    """
    manager = ConnectionManager(settings.REDIS_URL)
    await manager.startup()
    app.state.ws_manager = manager
    logger.info("Dispatch engine started", extra={"env": settings.ENV})
    yield
    await manager.shutdown()
    logger.info("Dispatch engine stopped")


app = FastAPI(
    title="Dispatch Engine",
    description="Production-grade delivery dispatch API",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow all origins in development; tighten in production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request, call_next):
    """
    Inject a unique request_id into the ContextVar at the start of every request.
    Every log line emitted during this request will carry this ID,
    making it easy to trace a request end-to-end through logs.
    """
    request_id = str(uuid.uuid4())
    token = request_id_var.set(request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    request_id_var.reset(token)
    return response


# Prometheus: auto-instrument all HTTP endpoints
# Exposes /metrics with per-route request counts, latency histograms, etc.
Instrumentator().instrument(app).expose(app)

# Register exception handlers
register_exception_handlers(app)

# Mount routers
app.include_router(health_router)
app.include_router(api_router)


# --- WebSocket endpoints ---

@app.websocket("/ws/orders/{order_id}")
async def ws_order(order_id: str, ws: WebSocket):
    """
    Subscribe to real-time events for a specific order.
    Events: order.status_changed, order.assigned
    """
    manager: ConnectionManager = ws.app.state.ws_manager
    topic = f"order_{order_id}"
    await manager.connect(topic, ws)
    try:
        # Keep the connection alive; the manager handles incoming Redis messages
        while True:
            await ws.receive_text()  # client can send pings; we just discard them
    except WebSocketDisconnect:
        await manager.disconnect(topic, ws)


@app.websocket("/ws/drivers/{driver_id}")
async def ws_driver(driver_id: str, ws: WebSocket):
    """
    Subscribe to real-time events for a specific driver.
    Events: driver.assignment_request, order.assigned
    """
    manager: ConnectionManager = ws.app.state.ws_manager
    topic = f"driver_{driver_id}"
    await manager.connect(topic, ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        await manager.disconnect(topic, ws)
