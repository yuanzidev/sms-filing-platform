"""FastAPI application entry point."""

import asyncio
import contextlib
import logging

import sentry_sdk
from fastapi import FastAPI
from fastapi.routing import APIRoute
from sqlmodel import Session
from starlette.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.core.db import engine
from app.services.backup_promoter import run_due_backup_promotions

logger = logging.getLogger(__name__)
_BACKUP_PROMOTION_INTERVAL_SECONDS = 600


async def _backup_promotion_loop() -> None:
    await asyncio.sleep(15)
    while True:
        try:
            with Session(engine) as session:
                result = run_due_backup_promotions(session)
                if result["promoted"] or result["batches_completed"]:
                    logger.info("T+1 backup promotion completed: %s", result)
        except Exception:
            logger.exception("T+1 backup promotion job failed")
        await asyncio.sleep(_BACKUP_PROMOTION_INTERVAL_SECONDS)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_backup_promotion_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    generate_unique_id_function=custom_generate_unique_id,
    lifespan=lifespan,
)

# Set all CORS enabled origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.all_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)
