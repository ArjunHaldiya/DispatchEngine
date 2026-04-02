from prometheus_client import Counter, Gauge, Histogram

# How many orders have been created since the server started
orders_created_total = Counter(
    "dispatch_orders_created_total",
    "Total orders created",
)

# How many orders have been successfully assigned a driver
orders_assigned_total = Counter(
    "dispatch_orders_assigned_total",
    "Total orders assigned",
)

# How many dispatch attempts failed because no driver was available
dispatch_failures_total = Counter(
    "dispatch_failures_total",
    "Assignment failures — no driver available",
)

# Current number of available drivers (a Gauge, not a Counter, because it goes up and down)
active_drivers_gauge = Gauge(
    "dispatch_active_drivers",
    "Currently available drivers",
)

# How long from order creation to assignment (in seconds)
# Buckets chosen to match realistic dispatch scenarios: 5s (instant) to 5min (slow)
assignment_duration_seconds = Histogram(
    "dispatch_assignment_duration_seconds",
    "Time from order creation to assignment",
    buckets=[5, 10, 30, 60, 120, 300],
)
