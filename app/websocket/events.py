from typing import TypedDict


class OrderStatusChangedEvent(TypedDict):
    event: str       # "order.status_changed"
    order_id: str
    status: str


class OrderAssignedEvent(TypedDict):
    event: str       # "order.assigned"
    order_id: str
    driver_id: str
    driver_name: str
    eta_minutes: int


class DriverAssignmentRequestEvent(TypedDict):
    event: str       # "driver.assignment_request"
    driver_id: str
    order_id: str
    pickup_address: str
    eta_minutes: int
