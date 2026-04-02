import asyncio
import json
from collections import defaultdict

import redis.asyncio as aioredis
from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.core.logging import logger


class ConnectionManager:
    """
    Manages WebSocket connections with Redis pub/sub as the message bus.

    Architecture:
      - Each topic (e.g. "order_abc123") maps to a Redis channel "dispatch:order_abc123"
      - Local dict: topic → set of WebSocket connections on THIS instance
      - When broadcast() is called, we publish to Redis
      - A background asyncio task subscribes to all channels and forwards messages
        to local WebSocket connections

    This design means the API is stateless: any instance can handle any WebSocket
    connection, and messages reach all connected clients regardless of which
    instance they connected to.
    """

    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._pubsub: aioredis.client.PubSub | None = None
        self._redis: aioredis.Redis | None = None
        self._listener_task: asyncio.Task | None = None

    async def startup(self) -> None:
        """Called on app startup to initialize Redis connections."""
        self._redis = aioredis.from_url(self.redis_url, decode_responses=True)
        self._pubsub = self._redis.pubsub()
        # Subscribe to a pattern so we pick up all dispatch: channels
        await self._pubsub.psubscribe("dispatch:*")
        # Start background listener
        self._listener_task = asyncio.create_task(self._listen())
        logger.info("WebSocket manager started")

    async def shutdown(self) -> None:
        """Called on app shutdown."""
        if self._listener_task:
            self._listener_task.cancel()
        if self._pubsub:
            await self._pubsub.punsubscribe("dispatch:*")
        if self._redis:
            await self._redis.aclose()
        logger.info("WebSocket manager shut down")

    async def connect(self, topic: str, ws: WebSocket) -> None:
        await ws.accept()
        self._connections[topic].add(ws)
        logger.info("WebSocket connected", extra={"topic": topic})

    async def disconnect(self, topic: str, ws: WebSocket) -> None:
        self._connections[topic].discard(ws)
        if not self._connections[topic]:
            del self._connections[topic]
        logger.info("WebSocket disconnected", extra={"topic": topic})

    async def broadcast(self, topic: str, event: dict) -> None:
        """
        Publish an event to the Redis channel for this topic.
        All instances subscribed to this channel will receive it
        and forward to their local WebSocket connections.
        """
        if self._redis:
            channel = f"dispatch:{topic}"
            await self._redis.publish(channel, json.dumps(event))

    async def _listen(self) -> None:
        """
        Background task that receives messages from Redis pub/sub
        and pushes them to local WebSocket connections.
        """
        try:
            async for message in self._pubsub.listen():
                if message["type"] != "pmessage":
                    continue

                # Extract topic from channel name "dispatch:{topic}"
                channel: str = message["channel"]
                topic = channel.removeprefix("dispatch:")
                data = message["data"]

                connections = self._connections.get(topic, set()).copy()
                if not connections:
                    continue

                dead = set()
                for ws in connections:
                    try:
                        await ws.send_text(data)
                    except (WebSocketDisconnect, RuntimeError):
                        dead.add(ws)

                # Clean up dead connections
                for ws in dead:
                    self._connections[topic].discard(ws)

        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.error("WebSocket listener error", exc_info=exc)
