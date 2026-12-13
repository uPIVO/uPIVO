"""Database schema introspection helpers for backwards-compatible queries."""

from __future__ import annotations

from weakref import WeakKeyDictionary

from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

_TABLE_CACHE: WeakKeyDictionary[Engine, dict[str, bool]] = WeakKeyDictionary()
_COLUMN_CACHE: WeakKeyDictionary[Engine, dict[tuple[str, str], bool]] = WeakKeyDictionary()


def _engine_for(db: Session) -> Engine | None:
    try:
        bind = db.get_bind()
    except Exception:
        return None
    if isinstance(bind, Engine):
        return bind
    return getattr(bind, "engine", None)


def clear_introspection_cache(engine: Engine | None = None) -> None:
    """Clear cached schema introspection results for one Engine or all Engines."""
    if engine is None:
        _TABLE_CACHE.clear()
        _COLUMN_CACHE.clear()
    else:
        _TABLE_CACHE.pop(engine, None)
        _COLUMN_CACHE.pop(engine, None)


def has_table(db: Session, table_name: str) -> bool:
    """Return True if `table_name` exists in the bound database.

    Only positive results are cached per Engine so DDL/migrations applied on
    the same Engine are picked up immediately without stale `False` entries.
    """
    engine = _engine_for(db)
    if engine is not None and _TABLE_CACHE.get(engine, {}).get(table_name):
        return True
    try:
        result = inspect(db.get_bind()).has_table(table_name)
    except Exception:
        return False
    if result and engine is not None:
        _TABLE_CACHE.setdefault(engine, {})[table_name] = True
    return result


def has_column(db: Session, table_name: str, column_name: str) -> bool:
    """Return True if `table_name` exists and contains `column_name`.

    Only positive results are cached per Engine so DDL/migrations applied on
    the same Engine are picked up immediately without stale `False` entries.
    """
    engine = _engine_for(db)
    key = (table_name, column_name)
    if engine is not None and _COLUMN_CACHE.get(engine, {}).get(key):
        return True
    try:
        inspector = inspect(db.get_bind())
        if not inspector.has_table(table_name):
            result = False
        else:
            columns = inspector.get_columns(table_name)
            result = any(col.get("name") == column_name for col in columns)
    except Exception:
        return False
    if result and engine is not None:
        _COLUMN_CACHE.setdefault(engine, {})[key] = True
    return result
