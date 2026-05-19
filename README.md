# Dispatch Engine

A production-grade delivery dispatch API. Assigns drivers to orders in real-time using nearest-driver matching, with WebSocket push notifications and full observability.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Clients                              │
│   (REST API clients)           (WebSocket subscribers)      │
└───────────────┬────────────────────────┬────────────────────┘
                │ HTTP                   │ WS
                ▼                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    FastAPI (async)                          │
│  Routes → Services → SQLAlchemy (asyncpg) → PostgreSQL 16  │
│                    ↕ Redis pub/sub ↕                        │
│            WebSocket ConnectionManager                      │
└────────────┬────────────────┬───────────────────────────────┘
             │                │
             ▼                ▼
     PostgreSQL 16        Redis 7
     (orders, drivers,    (WS pub/sub,
      merchants,           rate limit
      assignments)         storage)
             │
             ▼
     Prometheus ──→ Grafana
     (metrics)      (dashboards)
```

---

## Setup

### Prerequisites
- Docker + Docker Compose

### Run
```bash
cp .env.example .env
docker-compose up --build
```

Services:
- API: http://localhost:8000
- Grafana: http://localhost:3000 (admin/admin)
- Prometheus: http://localhost:9090

### Run migrations
```bash
docker-compose exec api alembic upgrade head
```

### Seed data
```bash
docker-compose exec api python scripts/seed.py
```

### Run tests
```bash
# Requires a local Postgres + Redis or run inside Docker
pytest tests/ -v --cov=app
```

---

## API Endpoints

### Orders
```bash
# Create order
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -d '{"merchant_id": "<uuid>", "pickup_address": "123 Main", "delivery_address": "456 Oak", "delivery_lat": 37.78, "delivery_lng": -122.41}'

# List orders (cursor paginated)
curl "http://localhost:8000/api/v1/orders?limit=20&status=pending"

# Get order
curl http://localhost:8000/api/v1/orders/<order_id>

# Update status
curl -X PATCH http://localhost:8000/api/v1/orders/<order_id>/status \
  -H "Content-Type: application/json" \
  -d '{"status": "picked_up"}'

# Cancel order
curl -X DELETE http://localhost:8000/api/v1/orders/<order_id>

# Assign driver
curl -X POST http://localhost:8000/api/v1/orders/<order_id>/assign
```

### Drivers
```bash
# Create driver
curl -X POST http://localhost:8000/api/v1/drivers \
  -H "Content-Type: application/json" \
  -d '{"name": "Alice", "phone": "+14155551234", "lat": 37.775, "lng": -122.419}'

# List drivers
curl "http://localhost:8000/api/v1/drivers?status=available"

# Update location
curl -X PATCH http://localhost:8000/api/v1/drivers/<driver_id>/location \
  -H "Content-Type: application/json" \
  -d '{"lat": 37.78, "lng": -122.42}'

# Update status
curl -X PATCH http://localhost:8000/api/v1/drivers/<driver_id>/status \
  -H "Content-Type: application/json" \
  -d '{"status": "available"}'
```

### WebSocket (real-time events)
```bash
# Subscribe to order events
wscat -c ws://localhost:8000/ws/orders/<order_id>

# Subscribe to driver events
wscat -c ws://localhost:8000/ws/drivers/<driver_id>
```

Events received:
```json
{"event": "order.assigned", "order_id": "...", "driver_id": "...", "driver_name": "Alice", "eta_minutes": 12}
{"event": "order.status_changed", "order_id": "...", "status": "picked_up"}
```

---
