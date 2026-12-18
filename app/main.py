"""StockFlow FastAPI application entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import domain_error_to_http, router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database import create_schema
from app.errors import DomainError


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    if get_settings().auto_create_schema:
        create_schema()
    yield


app = FastAPI(
    title="StockFlow",
    version="1.0.0",
    description="Transactional grocery inventory and automated replenishment service.",
    lifespan=lifespan,
)


@app.exception_handler(DomainError)
async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
    error = domain_error_to_http(exc)
    return JSONResponse(status_code=error.status_code, content={"detail": error.detail})


app.include_router(router)
