from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.digest import router as digest_router
from app.api.favorites import router as favorites_router
from app.api.feed import router as feed_router
from app.api.feedback import router as feedback_router
from app.api.habr import router as habr_router
from app.api.health import router as health_router
from app.api.interests import router as interests_router
from app.api.media import router as media_router
from app.api.onboarding import router as onboarding_router
from app.api.pipeline import router as pipeline_router
from app.api.source_discovery import router as source_discovery_router
from app.api.source_import import router as source_import_router
from app.api.users import source_preview_router, sources_router, topics_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(get_settings().log_level)
    yield
    if get_engine.cache_info().currsize:
        get_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Создаёт экземпляр FastAPI с явным CORSMiddleware и маршрутами приложения."""
    resolved_settings = settings or get_settings()
    allow_origins = resolved_settings.resolved_cors_allow_origins

    application = FastAPI(
        title="Upivo Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept"],
    )

    application.include_router(health_router)
    application.include_router(media_router)
    application.include_router(auth_router, prefix="/api")
    application.include_router(habr_router, prefix="/api")
    application.include_router(source_preview_router, prefix="/api")
    application.include_router(sources_router, prefix="/api")
    application.include_router(topics_router, prefix="/api")
    application.include_router(interests_router, prefix="/api")
    application.include_router(feedback_router, prefix="/api")
    application.include_router(feed_router, prefix="/api")
    application.include_router(digest_router, prefix="/api")
    application.include_router(favorites_router, prefix="/api")
    application.include_router(onboarding_router, prefix="/api")
    application.include_router(pipeline_router, prefix="/api")
    application.include_router(source_discovery_router, prefix="/api")
    application.include_router(source_import_router, prefix="/api")
    return application


app = create_app()

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        log_level=settings.log_level.lower(),
    )
