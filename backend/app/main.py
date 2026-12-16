import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from app.config import get_settings
from app.database.engine import create_all_tables
from app.logging_config import setup_logging
from app.api.health import router as health_router
from app.api.sessions import router as sessions_router
from app.api.chat import router as chat_router
from app.api.escalations import router as escalations_router
from app.api.feedback import router as feedback_router
from app.providers.factory import create_provider
from app.utils.error import make_error

settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.APP_LOG_LEVEL)
    await create_all_tables()
    create_provider(settings)
    yield

app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)

class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.headers.get("content-length"):
            size = int(request.headers["content-length"])
            if size > settings.MAX_REQUEST_BYTES:
                return JSONResponse(status_code=413, content={"detail": "Request too large"})
        return await call_next(request)

class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        request.state.correlation_id = correlation_id
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        return response

app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(CorrelationIdMiddleware)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    correlation_id = getattr(
        request.state,
        "correlation_id",
        "unknown",
    )

    validation_details = []

    for error in exc.errors():
        clean_error = {
            key: value
            for key, value in error.items()
            if key != "ctx"
        }
        validation_details.append(clean_error)

    err = make_error(
        "VALIDATION_ERROR",
        "Invalid request body",
        correlation_id,
        validation_details,
    )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=err,
    )

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    correlation_id = getattr(request.state, "correlation_id", "unknown")
    err = make_error("INTERNAL_ERROR", "An unexpected error occurred", correlation_id)
    return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=err)

app.include_router(health_router)
app.include_router(sessions_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(escalations_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
