import base64
import json
from datetime import datetime
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel

T = TypeVar("T")


class CursorPage(BaseModel, Generic[T]):
    """
    Cursor-based pagination response.

    Why cursor pagination instead of offset pagination (page=1, page=2...)?
    - Offset pagination: "skip N rows" — this requires the DB to scan and discard
      N rows on every request. On page 50 of a large table, that's expensive.
    - Cursor pagination: "give me rows after this specific row" — uses an index
      seek directly to the right position. Fast regardless of how deep you are.

    The cursor encodes (created_at, id) as a base64 JSON string so it's opaque
    to the client — they just pass it back as-is to get the next page.
    """
    items: list[T]
    next_cursor: str | None
    total_count: int


class ErrorResponse(BaseModel):
    error: str
    detail: str
    request_id: str


def encode_cursor(created_at: datetime, id: UUID) -> str:
    """Encode a (created_at, id) pair into an opaque base64 cursor string."""
    payload = {"created_at": created_at.isoformat(), "id": str(id)}
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode a cursor string back into (created_at, id)."""
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(payload["created_at"]), UUID(payload["id"])
    except Exception as exc:
        raise ValueError(f"Invalid cursor: {cursor}") from exc
