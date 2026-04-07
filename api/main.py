"""
main.py — FastAPI application for the BCEAO Open Data API.

Run locally:
    uvicorn api.main:app --reload --port 8000

Interactive docs:
    http://localhost:8000/docs      (Swagger UI)
    http://localhost:8000/redoc     (ReDoc)
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routers import datasets, series, data

app = FastAPI(
    title="BCEAO Open Data API",
    description="""
## BCEAO/UEMOA Macroeconomic Data API

Open access to economic and financial data published by the
**Banque Centrale des États de l'Afrique de l'Ouest (BCEAO)**
covering all 8 UEMOA member states.

### Coverage
- **39 datasets** — GDP, inflation, exchange rates, banking sector, balance of payments, public debt, and more
- **9 500+ series** — one per country/indicator combination
- **830 000+ observations** — from 1960 to 2025

### How to query
You never need to know a series code. Use the human-friendly `/v1/data` endpoints:
- **`/v1/data/value`** — a single number (e.g. Senegal GDP in 2022)
- **`/v1/data/series`** — a full time series
- **`/v1/data/cross-country`** — the same indicator for all 8 countries

### Discovery
Use `/v1/datasets`, `/v1/datasets/{code}/indicators`, and `/v1/series/search`
to explore what's available before querying.

### Countries
BENIN · BURKINA FASO · COTE D'IVOIRE · GUINEE BISSAU · MALI · NIGER · SENEGAL · TOGO
    """,
    version="0.1.0",
    contact={
        "name": "BCEAO Open Data",
        "url": "https://www.bceao.int",
    },
    license_info={
        "name": "MIT",
    },
)

# Allow all origins — this is a public read-only API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

# Register routers
app.include_router(datasets.router)
app.include_router(series.router)
app.include_router(data.router)


@app.get("/", include_in_schema=False)
def root():
    return {
        "name": "BCEAO Open Data API",
        "version": "0.1.0",
        "docs": "/docs",
        "status": "ok",
    }


@app.get("/health", tags=["System"], summary="Health check")
def health():
    """Return API liveness status. Always 200 while the process is running."""
    return {"status": "ok", "version": "0.1.0"}


@app.get("/health/db", tags=["System"], summary="Database health check")
def health_db():
    """Return database connectivity status and statistics."""
    from api.dependencies import get_db
    try:
        db = get_db()
        rows = db._query("""
            SELECT
                (SELECT COUNT(*) FROM datasets)        AS nb_datasets,
                (SELECT COUNT(*) FROM series)           AS nb_series,
                (SELECT COUNT(*) FROM observations)     AS nb_observations,
                (SELECT MAX(updated_at) FROM datasets)  AS last_updated
        """)
        stats = dict(rows[0])
        return {"status": "ok", "database": stats}
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "detail": str(exc)},
        )
