"""
/v1/data — high-level data access endpoints (no series code required).
"""

from fastapi import APIRouter, Query
from api.dependencies import get_db, http_error

router = APIRouter(prefix="/v1/data", tags=["Data"])


@router.get(
    "/value",
    summary="Get a single data point",
    response_description="A single numeric value for the requested period.",
)
def get_value(
    dataset: str = Query(..., description="Dataset code (e.g. 'IMECO', 'IHPC')"),
    indicator: str = Query(..., description="Indicator label or partial label (e.g. 'PIB nominal')"),
    country: str = Query(..., description="Country name or partial name (e.g. 'SENEGAL')"),
    year: int = Query(..., description="Year (e.g. 2022)"),
    month: int = Query(None, ge=1, le=12, description="Month 1–12 (for monthly series only)"),
):
    """
    Return a single observation for the given dataset, indicator, country and period.

    This is the simplest way to retrieve data — no series code knowledge required.

    **Examples:**
    - `?dataset=IMECO&indicator=PIB nominal&country=SENEGAL&year=2022`
    - `?dataset=TC_M&indicator=Cours du Dollar&country=ENSEMBLE UMOA&year=2025&month=12`

    Returns `null` if the observation exists but has no recorded value.
    Returns a 404 error if the series cannot be found.
    """
    try:
        db = get_db()
        value = db.get_value(dataset, indicator, country, year, month=month)
        info = db.get_series_info(db._resolve_series(dataset, indicator, country))
        return {
            "dataset": dataset.upper(),
            "indicator": info["label"],
            "country": info["country"],
            "year": year,
            "month": month,
            "value": value,
            "unit": info["unit"],
            "magnitude": info["magnitude"],
        }
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/series",
    summary="Get a full time series (no code required)",
    response_description="Time series data as a list of {date, value} objects.",
)
def get_series_by(
    dataset: str = Query(..., description="Dataset code (e.g. 'PIBN', 'IHPC')"),
    indicator: str = Query(..., description="Indicator label or partial label"),
    country: str = Query(..., description="Country name or partial name"),
    start: str = Query(None, description="Start date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
    end: str = Query(None, description="End date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
):
    """
    Return a full time series identified by dataset + indicator + country.

    No series code is needed — just describe what you're looking for.
    Partial matching is supported for both indicator and country.

    **Examples:**
    - `?dataset=IMECO&indicator=PIB nominal&country=MALI`
    - `?dataset=IHPC&indicator=Ensemble&country=BURKINA&start=2010`
    """
    try:
        db = get_db()
        s = db.get_series_by(dataset, indicator, country, start=start, end=end)
        info = db.get_series_info(db._resolve_series(dataset, indicator, country))

        observations = [
            {"date": str(date.date()), "value": val}
            for date, val in s.items()
            if val is not None
        ]

        return {
            "series_code": info["series_code"],
            "dataset": info["dataset"],
            "label": info["label"],
            "country": info["country"],
            "frequency": info["frequency"],
            "unit": info["unit"],
            "magnitude": info["magnitude"],
            "count": len(observations),
            "observations": observations,
        }
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/cross-country",
    summary="Compare one indicator across all UEMOA countries",
    response_description="Object with country names as keys and observation arrays as values.",
)
def get_cross_country(
    dataset: str = Query(..., description="Dataset code (e.g. 'IHPC')"),
    indicator: str = Query(..., description="Indicator label or partial label"),
    start: str = Query(None, description="Start date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
    end: str = Query(None, description="End date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
    include_union: bool = Query(False, description="Include 'ENSEMBLE UMOA' aggregate"),
):
    """
    Return one indicator for all UEMOA member states side by side.

    Ideal for cross-country comparisons and charts.

    **Example:**
    - `?dataset=IHPC&indicator=Ensemble&start=2015`
    - `?dataset=IMECO&indicator=PIB nominal`
    """
    try:
        db = get_db()
        df = db.get_cross_country(
            dataset, indicator, start=start, end=end,
            include_union=include_union,
        )

        # Build response: {country: [{date, value}, ...]}
        result = {}
        for country in df.columns:
            col = df[country].dropna()
            result[country] = [
                {"date": str(d.date()), "value": v}
                for d, v in col.items()
            ]

        return {
            "dataset": dataset.upper(),
            "indicator": indicator,
            "countries": list(result.keys()),
            "data": result,
        }
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/dataset",
    summary="Get all series in a dataset for a given country",
    response_description="Object with indicator names as keys and observation arrays as values.",
)
def get_dataset(
    dataset: str = Query(..., description="Dataset code (e.g. 'PIBN', 'IHPC')"),
    country: str = Query(None, description="Country name or partial name"),
    start: str = Query(None, description="Start date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
    end: str = Query(None, description="End date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
):
    """
    Return all indicators in a dataset for a given country as a single response.

    **Examples:**
    - `?dataset=PIBN&country=SENEGAL`
    - `?dataset=TC_M`
    """
    try:
        db = get_db()
        df = db.get_dataset(dataset, country=country, start=start, end=end)

        result = {}
        for col in df.columns:
            series = df[col].dropna()
            result[col] = [
                {"date": str(d.date()), "value": v}
                for d, v in series.items()
            ]

        return {
            "dataset": dataset.upper(),
            "country": country,
            "indicators": list(result.keys()),
            "data": result,
        }
    except Exception as exc:
        raise http_error(exc)
