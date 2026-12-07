"""FastAPI application factory.

Run locally:  uvicorn app.main:app --reload   (from the backend directory)
API docs:     /docs (Swagger UI) and /redoc; OpenAPI schema at /openapi.json
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import auth, intelligence, inventory, network, procurement, simulation, system, transfers
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import RequestLoggingMiddleware, configure_logging
from app.schemas.common import ErrorResponse

API_PREFIX = "/api/v1"

DESCRIPTION = """
MedFlux — multi-facility medicine supply intelligence (**simulated data only**).

* Every prediction exposes its calculation; every recommendation carries its evidence.
* Recommendations never move stock: transfers need approval (constraints re-verified) and explicit completion.
* Simulations run on a copy of the network state and never change inventory.

Authenticate with `POST /api/v1/auth/login`, then send `Authorization: Bearer <access_token>`.
Errors use one envelope: `{"error": {"code", "message", "details"}}`.
"""

ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Bad request"},
    401: {"model": ErrorResponse, "description": "Not authenticated"},
    403: {"model": ErrorResponse, "description": "Permission denied"},
    404: {"model": ErrorResponse, "description": "Not found"},
    409: {"model": ErrorResponse, "description": "Conflict (state changed, concurrent modification, idempotency)"},
    422: {"model": ErrorResponse, "description": "Validation failed or business rule violated"},
}


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="MedFlux API",
        version="1.0.0",
        description=DESCRIPTION,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    register_exception_handlers(app)

    api = APIRouter(prefix=API_PREFIX, responses=ERROR_RESPONSES)
    for module in (system, auth, network, inventory, intelligence, transfers, procurement, simulation):
        api.include_router(module.router)
    app.include_router(api)

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {"name": "MedFlux API", "docs": "/docs", "api": API_PREFIX, "simulated_data": True}

    return app


app = create_app()
