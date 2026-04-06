# bceaoapi

Python client for **BCEAO/UEMOA macroeconomic data** — open access to economic and financial statistics published by the Banque Centrale des États de l'Afrique de l'Ouest, covering all 8 UEMOA member states.

## Coverage

| | |
|--|--|
| **Datasets** | 39 (GDP, inflation, exchange rates, banking, balance of payments, public debt...) |
| **Series** | 9 500+ — one per country/indicator combination |
| **Observations** | 830 000+ — from 1960 to 2025 |
| **Countries** | BENIN · BURKINA FASO · CÔTE D'IVOIRE · GUINÉE BISSAU · MALI · NIGER · SÉNÉGAL · TOGO |

## Installation

```bash
pip install bceaoapi
```

To also build a local database from the BCEAO Excel files:

```bash
pip install bceaoapi[etl]
```

To run the REST API server:

```bash
pip install bceaoapi[api]
```

## Quick start

```python
from bceaoapi import BCEAO

b = BCEAO()  # connects to local bceao.db

# Single value — no series code needed
b.get_value("IMECO", "PIB nominal", "SENEGAL", 2022)
# → 17330.12

# Full time series
gdp = b.get_series_by("IMECO", "PIB nominal", "SENEGAL", start="2000")
gdp.plot(title="Senegal GDP (bn FCFA)")

# All 8 countries at once
inflation = b.get_cross_country("IHPC", "Ensemble", start="2015")
inflation.plot(title="UEMOA Inflation")

# Free-text search
b.search("taux de change", frequency="MONTHLY")
b.search("PIB", country="MALI")
```

## Discovery — finding what's available

```python
# Step 1: what datasets exist?
b.list_datasets()

# Step 2: what indicators are in a dataset?
b.list_indicators("IHPC")
# ['Alimentation', 'Ameublement', ..., 'Ensemble', 'Transport']

# Step 3: which countries have data?
b.list_countries("IHPC")
# ['BENIN', 'BURKINA FASO', "COTE D'IVOIRE", ..., 'TOGO']

# Step 4: retrieve
b.get_series_by("IHPC", "Ensemble", "BURKINA FASO", start="2010")
```

## All methods

| Method | Description |
|--------|-------------|
| `list_datasets()` | All datasets with coverage stats |
| `list_countries(dataset?)` | Available countries |
| `list_indicators(dataset, country?)` | Indicator labels in a dataset |
| `get_series_info(code)` | Metadata for a series |
| `get_series(code, start?, end?)` | Observations by series code → `pd.Series` |
| `get_series_by(dataset, indicator, country, start?, end?)` | Observations by name → `pd.Series` |
| `get_value(dataset, indicator, country, year, month?)` | Single data point → `float` |
| `get_cross_country(dataset, indicator, start?, end?)` | All countries side by side → `pd.DataFrame` |
| `get_dataset(dataset, country?, start?, end?)` | All indicators in a dataset → `pd.DataFrame` |
| `search(query, country?, dataset?, frequency?)` | Free-text search → `pd.DataFrame` |

## Error handling

```python
from bceaoapi.exceptions import SeriesNotFoundError, AmbiguousQueryError

try:
    b.get_series_by("PIBN", "PIB", "SENEGAL")
except AmbiguousQueryError as e:
    print(e)
    # 2 series match indicator='PIB'. Use a more specific label.
    # Matches found:
    #   - [KKKSR1012A0BP] PIB marchand (SENEGAL)
    #   - [KKKSR1013A0BP] PIB non marchand (SENEGAL)

try:
    b.get_series_by("IHPC", "does not exist", "MALI")
except SeriesNotFoundError as e:
    print(e)
    # No series found for: dataset='IHPC', indicator='does not exist', country='MALI'
    # Tip: use b.list_indicators('IHPC') to see exact labels.
```

## Building the local database

Download the Excel files from [edenpub.bceao.int](https://www.edenpub.bceao.int/rapport.php) into a `data/` directory, then run:

```bash
# Initialise the schema
python scripts/init_db.py

# Load all Excel files (takes ~2 minutes)
python scripts/etl.py

# Or use the CLI entry point
bceao-etl
```

## REST API

A public REST API is also available if you want to access the data via HTTP (e.g. from JavaScript, R, or any other language):

```bash
bceao-server --port 8000
```

| Endpoint | Description |
|----------|-------------|
| `GET /v1/datasets` | List all datasets |
| `GET /v1/datasets/{code}/indicators` | List indicators |
| `GET /v1/series/search?q=...` | Free-text search |
| `GET /v1/series/{id}/observations` | Observations by code |
| `GET /v1/data/value` | Single data point (no code) |
| `GET /v1/data/series` | Full series (no code) |
| `GET /v1/data/cross-country` | All countries side by side |

Interactive docs: `http://localhost:8000/docs`

## Data source

Data published by the [BCEAO](https://www.bceao.int) via [edenpub.bceao.int](https://www.edenpub.bceao.int/rapport.php).
This package is not affiliated with or endorsed by the BCEAO.

## License

MIT
