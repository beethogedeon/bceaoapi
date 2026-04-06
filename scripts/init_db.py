"""
init_db.py — Initialize the BCEAO database schema.

Supports both SQLite (local development) and PostgreSQL (production).
The target is chosen from the DATABASE_URL environment variable or CLI flag.

Usage:
    python scripts/init_db.py                                # SQLite → bceao.db
    python scripts/init_db.py --db-path /path/to/bceao.db   # SQLite at custom path
    DATABASE_URL=postgresql://... python scripts/init_db.py  # PostgreSQL
"""

import argparse
import os
import sys


# ─── Schema definitions ───────────────────────────────────────────────────────

SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS countries (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    code     TEXT UNIQUE NOT NULL,
    name     TEXT NOT NULL,
    iso3     TEXT,
    is_union INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS datasets (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT UNIQUE NOT NULL,
    name         TEXT NOT NULL,
    frequency    TEXT NOT NULL CHECK(frequency IN ('ANNUAL','MONTHLY')),
    source_file  TEXT,
    first_period TEXT,
    last_period  TEXT,
    updated_at   TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS series (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    series_code        TEXT UNIQUE NOT NULL,
    indicator_code     TEXT NOT NULL,
    dataset_id         INTEGER NOT NULL REFERENCES datasets(id),
    country_id         INTEGER NOT NULL REFERENCES countries(id),
    label              TEXT NOT NULL,
    unit               TEXT,
    magnitude          TEXT,
    source             TEXT,
    series_type        TEXT,
    observation_method TEXT,
    first_observation  TEXT,
    last_observation   TEXT,
    nb_observations    INTEGER DEFAULT 0,
    created_at         TEXT DEFAULT (datetime('now')),
    updated_at         TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS observations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id  INTEGER NOT NULL REFERENCES series(id),
    date       TEXT NOT NULL,
    value      REAL,
    is_revised INTEGER DEFAULT 0,
    UNIQUE(series_id, date)
);
CREATE TABLE IF NOT EXISTS import_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_code   TEXT,
    source_file    TEXT,
    file_hash      TEXT,
    rows_inserted  INTEGER DEFAULT 0,
    rows_updated   INTEGER DEFAULT 0,
    rows_skipped   INTEGER DEFAULT 0,
    status         TEXT,
    error_message  TEXT,
    started_at     TEXT,
    finished_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_series_indicator ON series(indicator_code);
CREATE INDEX IF NOT EXISTS idx_series_country   ON series(country_id);
CREATE INDEX IF NOT EXISTS idx_series_dataset   ON series(dataset_id);
CREATE INDEX IF NOT EXISTS idx_obs_series_date  ON observations(series_id, date);
"""

SCHEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS countries (
    id       SERIAL PRIMARY KEY,
    code     TEXT UNIQUE NOT NULL,
    name     TEXT NOT NULL,
    iso3     TEXT,
    is_union BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS datasets (
    id           SERIAL PRIMARY KEY,
    code         TEXT UNIQUE NOT NULL,
    name         TEXT NOT NULL,
    frequency    TEXT NOT NULL CHECK(frequency IN ('ANNUAL','MONTHLY')),
    source_file  TEXT,
    first_period TEXT,
    last_period  TEXT,
    updated_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS series (
    id                 SERIAL PRIMARY KEY,
    series_code        TEXT UNIQUE NOT NULL,
    indicator_code     TEXT NOT NULL,
    dataset_id         INTEGER NOT NULL REFERENCES datasets(id),
    country_id         INTEGER NOT NULL REFERENCES countries(id),
    label              TEXT NOT NULL,
    unit               TEXT,
    magnitude          TEXT,
    source             TEXT,
    series_type        TEXT,
    observation_method TEXT,
    first_observation  TEXT,
    last_observation   TEXT,
    nb_observations    INTEGER DEFAULT 0,
    created_at         TIMESTAMPTZ DEFAULT NOW(),
    updated_at         TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS observations (
    id         BIGSERIAL PRIMARY KEY,
    series_id  INTEGER NOT NULL REFERENCES series(id),
    date       TEXT NOT NULL,
    value      DOUBLE PRECISION,
    is_revised BOOLEAN DEFAULT FALSE,
    UNIQUE(series_id, date)
);
CREATE TABLE IF NOT EXISTS import_log (
    id             SERIAL PRIMARY KEY,
    dataset_code   TEXT,
    source_file    TEXT,
    file_hash      TEXT,
    rows_inserted  INTEGER DEFAULT 0,
    rows_updated   INTEGER DEFAULT 0,
    rows_skipped   INTEGER DEFAULT 0,
    status         TEXT,
    error_message  TEXT,
    started_at     TIMESTAMPTZ,
    finished_at    TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_series_indicator ON series(indicator_code);
CREATE INDEX IF NOT EXISTS idx_series_country   ON series(country_id);
CREATE INDEX IF NOT EXISTS idx_series_dataset   ON series(dataset_id);
CREATE INDEX IF NOT EXISTS idx_obs_series_date  ON observations(series_id, date);
"""

COUNTRIES = [
    ("AAA", "COTE D'IVOIRE",  "CIV", False),
    ("BBB", "BENIN",           "BEN", False),
    ("CCC", "BURKINA FASO",    "BFA", False),
    ("DDD", "MALI",            "MLI", False),
    ("HHH", "NIGER",           "NER", False),
    ("KKK", "SENEGAL",         "SEN", False),
    ("SSS", "GUINEE BISSAU",   "GNB", False),
    ("TTT", "TOGO",            "TGO", False),
    ("ZZZ", "ENSEMBLE UMOA",   None,  True),
]


# ─── Init functions ───────────────────────────────────────────────────────────

def init_sqlite(db_path: str) -> None:
    import sqlite3
    from pathlib import Path
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQLITE)
    conn.executemany(
        "INSERT OR IGNORE INTO countries (code, name, iso3, is_union) VALUES (?,?,?,?)",
        COUNTRIES,
    )
    conn.commit()
    conn.close()
    print(f"SQLite database initialized: {Path(db_path).resolve()}")
    print(f"  {len(COUNTRIES)} countries inserted.")


def init_postgres(db_url: str) -> None:
    try:
        import psycopg2
    except ImportError:
        print("Error: psycopg2-binary is required.\n"
              "Install it with: pip install psycopg2-binary", file=sys.stderr)
        sys.exit(1)

    # Normalise Railway's postgres:// to postgresql://
    db_url = db_url.replace("postgres://", "postgresql://", 1)
    conn = psycopg2.connect(db_url)
    conn.autocommit = False
    cur = conn.cursor()

    for statement in SCHEMA_POSTGRES.strip().split(";"):
        stmt = statement.strip()
        if stmt:
            cur.execute(stmt)

    cur.executemany(
        """INSERT INTO countries (code, name, iso3, is_union) VALUES (%s, %s, %s, %s)
           ON CONFLICT (code) DO NOTHING""",
        COUNTRIES,
    )
    conn.commit()
    cur.close()
    conn.close()
    print(f"PostgreSQL database initialized: {db_url.split('@')[-1]}")
    print(f"  {len(COUNTRIES)} countries inserted.")


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize the BCEAO database.")
    parser.add_argument("--db-path", default="bceao.db",
                        help="SQLite path (default: bceao.db). Ignored if DATABASE_URL is set.")
    args = parser.parse_args()

    db_url = os.environ.get("DATABASE_URL", "")
    if db_url.startswith(("postgresql://", "postgres://")):
        init_postgres(db_url)
    else:
        init_sqlite(args.db_path)
