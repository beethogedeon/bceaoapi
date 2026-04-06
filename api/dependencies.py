"""
Shared FastAPI dependencies — database connection and error mapping.

The backend is chosen automatically from the environment:
  - DATABASE_URL set to a postgresql:// URL → PostgreSQL (production)
  - DATABASE_URL set to a sqlite:/// path   → SQLite at that path
  - DATABASE_URL not set                    → SQLite at the default bceao.db path
"""

import os
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException

from bceaoapi import BCEAO
from bceaoapi.exceptions import (
    AmbiguousQueryError,
    DatasetNotFoundError,
    SeriesNotFoundError,
)

_DEFAULT_DB = Path(__file__).parent.parent / "bceao.db"


@lru_cache(maxsize=1)
def get_db() -> BCEAO:
    """
    Return a shared BCEAO client connected to the database.
    Created once at startup and reused for every request.

    Priority order:
    1. DATABASE_URL env var (postgresql:// or sqlite:///)
    2. Local bceao.db file next to this repo
    """
    db_url = os.environ.get("DATABASE_URL", "")

    if db_url.startswith(("postgresql://", "postgres://")):
        # Railway and most cloud providers set DATABASE_URL directly
        # Railway uses postgres:// — normalise to postgresql://
        db_url = db_url.replace("postgres://", "postgresql://", 1)
        return BCEAO(db_url=db_url)

    if db_url.startswith("sqlite:///"):
        db_path = db_url.removeprefix("sqlite:///")
        return BCEAO(db_path=db_path)

    # Fallback: local SQLite file
    return BCEAO(db_path=_DEFAULT_DB)


def http_error(exc: Exception) -> HTTPException:
    """Map bceaoapi exceptions to the appropriate HTTP status codes."""
    if isinstance(exc, (SeriesNotFoundError, DatasetNotFoundError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AmbiguousQueryError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))
