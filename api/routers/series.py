"""
/v1/series — series metadata and search endpoints.
"""

from fastapi import APIRouter, Query
from api.dependencies import get_db, http_error

router = APIRouter(prefix="/v1/series", tags=["Series"])


@router.get(
    "/search",
    summary="Search series by keyword",
    response_description="List of matching series with metadata.",
)
def search_series(
    q: str = Query(..., min_length=2, description="Keywords to search for"),
    country: str = Query(None, description="Filter by country name (partial match)"),
    dataset: str = Query(None, description="Filter by dataset code (e.g. 'IHPC')"),
    frequency: str = Query(None, description="'ANNUAL' or 'MONTHLY'"),
    limit: int = Query(30, ge=1, le=200, description="Maximum number of results"),
):
    """
    Full-text search across series labels and dataset names.

    All keywords must be present (AND logic). Matching is case-insensitive
    and partial (substring match).

    **Examples:**
    - `?q=inflation` — all inflation-related series
    - `?q=PIB&country=SENEGAL` — GDP series for Senegal
    - `?q=dollar&frequency=MONTHLY` — monthly dollar exchange rate series
    """
    try:
        db = get_db()
        df = db.search(q, country=country, dataset=dataset,
                       frequency=frequency, limit=limit)
        return df.to_dict(orient="records")
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/{series_id}",
    summary="Get series metadata",
    response_description="Full metadata for the requested series.",
)
def get_series_info(series_id: str):
    """
    Return complete metadata for a series identified by its code.

    Series codes follow the pattern `[COUNTRY_PREFIX][INDICATOR_CODE]`,
    e.g. `KKKSR1015A0BP` (Senegal nominal GDP).

    Use `/v1/series/search` to discover series codes.
    """
    try:
        db = get_db()
        return db.get_series_info(series_id)
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/{series_id}/observations",
    summary="Get observations for a series",
    response_description="Time series data as a list of {date, value} objects.",
)
def get_observations(
    series_id: str,
    start: str = Query(None, description="Start date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
    end: str = Query(None, description="End date: 'YYYY', 'YYYY-MM', or 'YYYY-MM-DD'"),
):
    """
    Return observations for a series, optionally filtered by date range.

    Dates are stored as end-of-period:
    - Annual series: `YYYY-12-31`
    - Monthly series: last day of the month

    Missing observations (NULL values) are excluded from the response.
    """
    try:
        db = get_db()
        info = db.get_series_info(series_id)
        s = db.get_series(series_id, start=start, end=end)

        observations = [
            {"date": str(date.date()), "value": val}
            for date, val in s.items()
            if val is not None
        ]

        return {
            "series_code": series_id,
            "label": info["label"],
            "country": info["country"],
            "dataset": info["dataset"],
            "frequency": info["frequency"],
            "unit": info["unit"],
            "magnitude": info["magnitude"],
            "count": len(observations),
            "observations": observations,
        }
    except Exception as exc:
        raise http_error(exc)
