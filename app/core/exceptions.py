from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import logger, request_id_var


def _error_body(error: str, detail: str, request: Request) -> dict:
    return {
        "error": error,
        "detail": detail,
        "request_id": request_id_var.get(""),
    }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        error_map = {
            404: "not_found",
            409: "conflict",
            422: "unprocessable_entity",
            429: "rate_limit_exceeded",
        }
        error = error_map.get(exc.status_code, "http_error")
        logger.warning(
            "HTTP exception",
            extra={"status_code": exc.status_code, "detail": exc.detail},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(error, str(exc.detail), request),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # Flatten Pydantic validation errors into a readable string
        errors = "; ".join(
            f"{' -> '.join(str(loc) for loc in e['loc'])}: {e['msg']}"
            for e in exc.errors()
        )
        logger.warning("Validation error", extra={"errors": errors})
        return JSONResponse(
            status_code=422,
            content=_error_body("validation_error", errors, request),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error("Unhandled exception", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=_error_body(
                "internal_server_error",
                "An unexpected error occurred.",
                request,
            ),
        )
