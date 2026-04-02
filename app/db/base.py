from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """All ORM models inherit from this. It holds the shared metadata registry."""
    pass


class TimestampMixin:
    """
    Adds created_at / updated_at to any model.

    server_default=func.now() → the DB generates the value on INSERT.
    onupdate=func.now() → SQLAlchemy sends CURRENT_TIMESTAMP on every UPDATE.

    Using server-side defaults is safer than Python-side datetime.utcnow()
    because the DB clock is authoritative and avoids drift in distributed systems.
    """
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
