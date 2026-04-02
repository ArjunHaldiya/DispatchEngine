import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Assignment(Base):
    """
    Links an order to a driver. One-to-one with orders (a single order
    can only be assigned once). The assignment row is the source of truth
    for which driver is handling which order.
    """
    __tablename__ = "assignments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default="uuid_generate_v4()",
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,  # Enforces one assignment per order at the DB level
        index=True,
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("drivers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=True)

    # Relationships
    order: Mapped["Order"] = relationship("Order", back_populates="assignment")
    driver: Mapped["Driver"] = relationship("Driver", back_populates="assignments")

    def __repr__(self) -> str:
        return f"<Assignment order={self.order_id} driver={self.driver_id}>"
