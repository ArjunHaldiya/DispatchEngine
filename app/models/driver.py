import enum
import uuid

from sqlalchemy import Enum, Float, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class DriverStatus(str, enum.Enum):
    """
    str + enum.Enum: the value IS the string (e.g. DriverStatus.available == "available").
    This means JSON serialization works without extra conversion.

    Transitions:
      available → en_route  (when assigned an order)
      en_route  → available (when order delivered)
      available → offline   (driver goes off-duty)
      offline   → available (driver comes back on-duty)
    """
    available = "available"
    en_route = "en_route"
    offline = "offline"


VALID_DRIVER_TRANSITIONS: dict[DriverStatus, set[DriverStatus]] = {
    DriverStatus.available: {DriverStatus.en_route, DriverStatus.offline},
    DriverStatus.en_route: {DriverStatus.available},
    DriverStatus.offline: {DriverStatus.available},
}


class Driver(Base, TimestampMixin):
    __tablename__ = "drivers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default="uuid_generate_v4()",
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    lat: Mapped[float] = mapped_column(Float, nullable=True)
    lng: Mapped[float] = mapped_column(Float, nullable=True)
    status: Mapped[DriverStatus] = mapped_column(
        Enum(DriverStatus, name="driver_status"),
        nullable=False,
        default=DriverStatus.offline,
        server_default=DriverStatus.offline.value,
    )

    # One driver → many assignments
    assignments: Mapped[list["Assignment"]] = relationship(
        "Assignment", back_populates="driver"
    )

    def __repr__(self) -> str:
        return f"<Driver id={self.id} name={self.name!r} status={self.status}>"
