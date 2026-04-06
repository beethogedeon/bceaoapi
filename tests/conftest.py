"""
Pytest fixtures shared across all tests.
"""

import pytest
from pathlib import Path

from bceaoapi import BCEAO

# Assumes tests are run from the project root where bceao.db exists
DB_PATH = Path(__file__).parent.parent / "bceao.db"


@pytest.fixture(scope="session")
def db() -> BCEAO:
    """Shared BCEAO client for the entire test session."""
    if not DB_PATH.exists():
        pytest.skip("bceao.db not found — run `python scripts/etl.py` first")
    return BCEAO(db_path=DB_PATH)


@pytest.fixture(scope="session")
def api_client():
    """FastAPI test client."""
    try:
        from fastapi.testclient import TestClient
        from api.main import app
        return TestClient(app)
    except ImportError:
        pytest.skip("fastapi or httpx not installed")
