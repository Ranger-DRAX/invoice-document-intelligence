"""FastAPI application entry point."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.corrections import router as corrections_router
from app.api.documents import router as documents_router
from app.api.results import router as results_router
from app.api.search import router as search_router
from app.config import get_settings
from app.exceptions import AppError, DocumentNotFoundError, InvalidStateTransitionError
from app.logging import configure_logging
from app.schemas.api import ErrorResponse


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Invoice Document Intelligence API",
        version="0.1.0",
        description="Automated invoice ingestion, OCR, AI extraction, validation, and search.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DocumentNotFoundError)
    def handle_not_found(_request: Request, exc: DocumentNotFoundError) -> JSONResponse:
        body = ErrorResponse(error="Not Found", detail=exc.message, code=exc.code)
        return JSONResponse(status_code=404, content=body.model_dump())

    @app.exception_handler(InvalidStateTransitionError)
    def handle_invalid_state(_request: Request, exc: InvalidStateTransitionError) -> JSONResponse:
        body = ErrorResponse(error="Conflict", detail=exc.message, code=exc.code)
        return JSONResponse(status_code=409, content=body.model_dump())

    @app.exception_handler(AppError)
    def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        body = ErrorResponse(error="Bad Request", detail=exc.message, code=exc.code)
        return JSONResponse(status_code=400, content=body.model_dump())

    app.include_router(documents_router)
    app.include_router(results_router)
    app.include_router(corrections_router)
    app.include_router(search_router)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.app_env}

    return app


app = create_app()
