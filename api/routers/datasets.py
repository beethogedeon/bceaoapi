"""
/v1/datasets — dataset catalogue endpoints.
"""

from fastapi import APIRouter
from api.dependencies import get_db, http_error

router = APIRouter(prefix="/v1/datasets", tags=["Datasets"])


@router.get(
    "",
    summary="List all datasets",
    response_description="Array of dataset objects with coverage statistics.",
)
def list_datasets():
    """
    Return all available datasets with their metadata and coverage statistics.

    Each dataset corresponds to one Excel file published by the BCEAO
    (e.g. IHPC for consumer price indices, PIBN for nominal GDP, TC_M for
    monthly exchange rates).
    """
    try:
        db = get_db()
        df = db.list_datasets()
        return df.to_dict(orient="records")
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/{code}/countries",
    summary="List countries in a dataset",
)
def list_countries(code: str):
    """
    Return the list of countries that have data in the given dataset.
    """
    try:
        db = get_db()
        return db.list_countries(dataset=code)
    except Exception as exc:
        raise http_error(exc)


@router.get(
    "/{code}/indicators",
    summary="List indicators in a dataset",
)
def list_indicators(code: str, country: str = None):
    """
    Return the list of indicator labels available in the given dataset.

    Pass `country` to filter to a specific country's indicators.
    """
    try:
        db = get_db()
        return db.list_indicators(dataset=code, country=country)
    except Exception as exc:
        raise http_error(exc)
