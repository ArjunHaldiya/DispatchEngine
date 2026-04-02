import logging
import sys
from contextvars import ContextVar

from pythonjsonlogger import jsonlogger

# This context variable stores the request_id for the current async task.
# Because it's a ContextVar (not a plain global), each async request gets
# its own isolated copy — no cross-request contamination.
request_id_var: ContextVar[str] = ContextVar("request_id", default="")


class RequestIdFilter(logging.Filter):
    """Injects the current request_id into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get("")
        return True


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("dispatch")
    logger.setLevel(logging.DEBUG)

    handler = logging.StreamHandler(sys.stdout)

    # JsonFormatter produces one JSON object per log line.
    # Fields listed here are always included; extra fields can be passed via extra={}.
    formatter = jsonlogger.JsonFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
        rename_fields={"asctime": "timestamp", "levelname": "level", "name": "logger"},
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    handler.setFormatter(formatter)
    handler.addFilter(RequestIdFilter())

    logger.addHandler(handler)
    logger.propagate = False
    return logger


logger = setup_logging()
