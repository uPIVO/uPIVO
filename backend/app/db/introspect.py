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


def has_table(db: Session, table_name: str) -> bool:
    """Return True if `table_name` exists in the bound database (cached per Engine)."""
    engine = _engine_for(db)
    if engine is not None:
        cache = _TABLE_CACHE.setdefault(engine, {})
        if table_name in cache:
            return cache[table_name]
    try:
        result = inspect(db.get_bind()).has_table(table_name)
    except Exception:
        return False
    if engine is not None:
        _TABLE_CACHE.setdefault(engine, {})[table_name] = result
    return result


def has_column(db: Session, table_name: str, column_name: str) -> bool:
    """Return True if `table_name` exists and contains `column_name` (cached per Engine)."""
    engine = _engine_for(db)
    key = (table_name, column_name)
    if engine is not None:
        cache = _COLUMN_CACHE.setdefault(engine, {})
        if key in cache:
            return cache[key]
    try:
        inspector = inspect(db.get_bind())
        if not inspector.has_table(table_name):
            result = False
        else:
            columns = inspector.get_columns(table_name)
            result = any(col.get("name") == column_name for col in columns)
    except Exception:
        return False
    if engine is not None:
        _COLUMN_CACHE.setdefault(engine, {})[key] = result
    return result
