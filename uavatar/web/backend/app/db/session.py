from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, connect_args={"connect_timeout": 3})


@lru_cache
def get_sessionmaker() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def database_ok() -> bool:
    if not get_settings().database_url:
        return False
    try:
        with get_engine().connect() as c:
            c.execute(text("select 1"))
        return True
    except Exception:  # noqa: BLE001 - readiness reports a boolean only, never connection details
        return False
