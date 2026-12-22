from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    raw_url = settings.database_url.get_secret_value()
    url = make_url(raw_url)
    engine_kwargs: dict[str, object] = {
        "pool_pre_ping": True,
        "hide_parameters": True,
    }
    if not url.get_backend_name().startswith("sqlite"):
        engine_kwargs["pool_size"] = settings.db_pool_size
        engine_kwargs["max_overflow"] = settings.db_max_overflow
        engine_kwargs["connect_args"] = {"connect_timeout": 5}
    return create_engine(raw_url, **engine_kwargs)


def get_db() -> Generator[Session, None, None]:
    with Session(get_engine()) as session:
        yield session
