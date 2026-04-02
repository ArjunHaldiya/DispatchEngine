"""
Seed the database with realistic test data using Faker.
Run with: python scripts/seed.py
"""
import asyncio
import os
import random

from faker import Faker

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://dispatch:dispatch@localhost:5432/dispatch")

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models.assignment  # noqa — must import all models so SQLAlchemy resolves relationships
from app.models.driver import Driver, DriverStatus
from app.models.merchant import Merchant
from app.models.order import Order, OrderStatus

fake = Faker()

# San Francisco bounding box
SF_LAT = (37.70, 37.83)
SF_LNG = (-122.52, -122.35)


def random_sf_coords():
    return random.uniform(*SF_LAT), random.uniform(*SF_LNG)


async def seed():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with SessionLocal() as db:
        # 5 Merchants
        merchants = []
        for _ in range(5):
            lat, lng = random_sf_coords()
            m = Merchant(
                name=fake.company(),
                address=fake.address().replace("\n", ", "),
                lat=lat,
                lng=lng,
            )
            db.add(m)
            merchants.append(m)

        await db.flush()
        print(f"Created {len(merchants)} merchants")

        # 20 Drivers (mix of statuses)
        drivers = []
        statuses = [DriverStatus.available] * 12 + [DriverStatus.offline] * 8
        random.shuffle(statuses)

        for i, status in enumerate(statuses):
            lat, lng = random_sf_coords()
            d = Driver(
                name=fake.name(),
                phone=fake.unique.numerify("+1415#######"),
                lat=lat,
                lng=lng,
                status=status,
            )
            db.add(d)
            drivers.append(d)

        await db.flush()
        print(f"Created {len(drivers)} drivers ({statuses.count(DriverStatus.available)} available)")

        # 10 Pending Orders
        for _ in range(10):
            lat, lng = random_sf_coords()
            merchant = random.choice(merchants)
            o = Order(
                merchant_id=merchant.id,
                pickup_address=merchant.address,
                delivery_address=fake.address().replace("\n", ", "),
                delivery_lat=lat,
                delivery_lng=lng,
                status=OrderStatus.pending,
            )
            db.add(o)

        await db.commit()
        print("Created 10 pending orders")
        print("Seed complete!")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
