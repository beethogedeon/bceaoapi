"""
etl.py — ETL pipeline: BCEAO Excel files → SQLite or PostgreSQL.

Parses all .xlsx files from the data/ directory (wide format) into a
normalised long format and loads them into the database.

Source file structure:
    Row 1  : Dataset title
    Row 2  : Column headers (PAYS, CODE, LIBELLE, ..., periods...)
    Rows 3+: One row = one time series

Usage:
    python scripts/etl.py                                  # SQLite bceao.db
    python scripts/etl.py --data-dir ./data --db-path ./bceao.db
    python scripts/etl.py --file "IHPC - INDICE DES PRIX.xlsx"
    python scripts/etl.py --dry-run                        # parse only, no writes
    DATABASE_URL=postgresql://... python scripts/etl.py    # PostgreSQL
"""

import os
import hashlib
import argparse
import calendar
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional, Union

import openpyxl

# ─── Configuration du logging ────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Database adapter (SQLite + PostgreSQL) ──────────────────────────────────

class DbAdapter:
    """
    Thin wrapper that normalises SQLite and psycopg2 differences:
      - placeholder: ? (SQLite) vs %s (PostgreSQL)
      - timestamp:   datetime('now') vs NOW()
      - min/max in upsert: MIN/MAX vs LEAST/GREATEST
      - boolean:     0/1 vs FALSE/TRUE
    """

    def __init__(self, conn, mode: str) -> None:
        self._conn = conn
        self._mode = mode  # 'sqlite' | 'postgres'

    # ── SQL adaptation ────────────────────────────────────────────────────────

    def _adapt(self, sql: str) -> str:
        if self._mode != "postgres":
            return sql
        sql = sql.replace("?", "%s")
        sql = sql.replace("datetime('now')", "NOW()")
        # SQLite MIN/MAX inside ON CONFLICT → PostgreSQL LEAST/GREATEST
        sql = sql.replace(
            "MIN(datasets.first_period, excluded.first_period)",
            "LEAST(datasets.first_period, EXCLUDED.first_period)",
        )
        sql = sql.replace(
            "MAX(datasets.last_period, excluded.last_period)",
            "GREATEST(datasets.last_period, EXCLUDED.last_period)",
        )
        sql = sql.replace(
            "MIN(series.first_observation, excluded.first_observation)",
            "LEAST(series.first_observation, EXCLUDED.first_observation)",
        )
        sql = sql.replace(
            "MAX(series.last_observation, excluded.last_observation)",
            "GREATEST(series.last_observation, EXCLUDED.last_observation)",
        )
        return sql

    # ── Execution helpers ─────────────────────────────────────────────────────

    def execute(self, sql: str, params=()):
        sql = self._adapt(sql)
        if self._mode == "postgres":
            cur = self._conn.cursor()
            cur.execute(sql, params)
            return cur
        return self._conn.execute(sql, params)

    def executemany(self, sql: str, params_list) -> None:
        sql = self._adapt(sql)
        if self._mode == "postgres":
            cur = self._conn.cursor()
            cur.executemany(sql, params_list)
        else:
            self._conn.executemany(sql, params_list)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


# ─── Constantes ──────────────────────────────────────────────────────────────

META_COLS = [
    "PAYS", "CODE", "LIBELLE", "UNITE DE MESURE",
    "MAGNITUDE", "SOURCE", "TYPE SERIE", "METHODE OBSERVATION",
]
N_META = len(META_COLS)

# Mapping préfixe du code série → code pays interne
COUNTRY_PREFIX = {
    "AAA": "AAA",  # Côte d'Ivoire
    "BBB": "BBB",  # Bénin
    "CCC": "CCC",  # Burkina Faso
    "DDD": "DDD",  # Mali
    "HHH": "HHH",  # Niger
    "KKK": "KKK",  # Sénégal
    "SSS": "SSS",  # Guinée-Bissau
    "TTT": "TTT",  # Togo
    "ZZZ": "ZZZ",  # Ensemble UMOA
}

# Mois en français → numéro
MONTHS_FR = {
    "JAN": 1, "FEV": 2, "MAR": 3, "AVR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AOU": 8, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


# ─── Dataclasses ─────────────────────────────────────────────────────────────

@dataclass
class DatasetMeta:
    code: str
    name: str
    frequency: str          # 'ANNUAL' ou 'MONTHLY'
    source_file: str
    first_period: Optional[str] = None
    last_period: Optional[str] = None


@dataclass
class SeriesRow:
    series_code: str
    indicator_code: str     # series_code sans les 3 premiers caractères (pays)
    country_code: str       # 'AAA', 'KKK', etc.
    label: str
    unit: str
    magnitude: str
    source: str
    series_type: str
    observation_method: str
    observations: dict = field(default_factory=dict)  # {date_str: float|None}


@dataclass
class ImportStats:
    dataset_code: str
    source_file: str
    file_hash: str
    series_seen: int = 0
    obs_inserted: int = 0
    obs_updated: int = 0
    obs_skipped: int = 0
    errors: list = field(default_factory=list)


# ─── Parsing des dates ────────────────────────────────────────────────────────

def parse_period(period_str: str) -> Optional[str]:
    """
    Convertit une période Excel en date ISO 'YYYY-MM-DD' (fin de période).

    Exemples :
        '1960'    → '1960-12-31'  (annuel : fin d'année)
        'JAN1960' → '1960-01-31'  (mensuel : fin de mois)
        'FEV2024' → '2024-02-29'  (gère les années bissextiles)
    """
    s = str(period_str).strip()
    try:
        if re.fullmatch(r"\d{4}", s):
            # Annuel
            year = int(s)
            return f"{year}-12-31"
        elif re.fullmatch(r"[A-Z]{3}\d{4}", s):
            # Mensuel : ex. 'JAN1960', 'FEV2024'
            month_abbr = s[:3].upper()
            year = int(s[3:])
            month = MONTHS_FR.get(month_abbr)
            if month is None:
                log.warning(f"Mois inconnu : '{month_abbr}' dans '{s}'")
                return None
            last_day = calendar.monthrange(year, month)[1]
            return f"{year}-{month:02d}-{last_day:02d}"
        else:
            log.warning(f"Format de période non reconnu : '{s}'")
            return None
    except (ValueError, OverflowError) as e:
        log.warning(f"Erreur parsing période '{s}': {e}")
        return None


def parse_value(raw) -> Optional[float]:
    """
    Convertit une valeur brute Excel en float.
    Gère : None, '-', '', chaînes avec virgule décimale ('246,000').
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if s in ("-", "", "N/A", "n/a", "na", "#N/A"):
        return None
    # Remplacer la virgule par un point (format français)
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        log.warning(f"Valeur non convertible : '{raw}'")
        return None


# ─── Parsing d'un fichier Excel ───────────────────────────────────────────────

def infer_dataset_code(filename: str) -> str:
    """Extrait le code dataset depuis le nom de fichier. Ex: 'IHPC - ...' → 'IHPC'."""
    base = Path(filename).stem
    # Le code est tout ce qui précède le premier ' - ' ou espace
    code = re.split(r"\s*-\s*|\s", base)[0]
    # Retirer les suffixes numériques '_1', '_2', etc.
    code = re.sub(r"_\d+$", "", code)
    return code.upper()


def infer_frequency(first_period: str) -> str:
    """Détermine si la fréquence est annuelle ou mensuelle."""
    s = str(first_period).strip()
    if re.fullmatch(r"\d{4}", s):
        return "ANNUAL"
    return "MONTHLY"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_excel_file(path: Path) -> tuple[DatasetMeta, list[SeriesRow]]:
    """
    Parse un fichier Excel BCEAO.

    Retourne :
        - DatasetMeta : métadonnées du dataset
        - list[SeriesRow] : liste des séries avec leurs observations
    """
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]  # toujours la première feuille

    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    if len(rows) < 3:
        raise ValueError(f"Fichier trop court (< 3 lignes) : {path.name}")

    # Ligne 1 : titre complet
    title = str(rows[0][0]).strip() if rows[0][0] else path.stem

    # Ligne 2 : en-têtes
    header = [str(v).strip() if v is not None else "" for v in rows[1]]

    # Identifier les colonnes de périodes (tout après les 8 meta colonnes)
    period_cols = [h for h in header[N_META:] if h]

    if not period_cols:
        raise ValueError(f"Aucune colonne de période trouvée : {path.name}")

    frequency = infer_frequency(period_cols[0])
    dataset_code = infer_dataset_code(path.name)

    # Convertir les périodes en dates ISO
    period_dates = []
    for p in period_cols:
        d = parse_period(p)
        period_dates.append(d)  # peut être None si parsing échoue

    # Construire le dataset meta
    valid_dates = [d for d in period_dates if d is not None]
    dataset = DatasetMeta(
        code=dataset_code,
        name=title,
        frequency=frequency,
        source_file=path.name,
        first_period=min(valid_dates) if valid_dates else None,
        last_period=max(valid_dates) if valid_dates else None,
    )

    # Lignes 3+ : séries de données
    series_list = []
    for row_idx, raw_row in enumerate(rows[2:], start=3):
        # Ignorer les lignes vides
        if not any(raw_row):
            continue

        # Métadonnées de la série
        country_name = str(raw_row[0]).strip() if raw_row[0] else ""
        series_code  = str(raw_row[1]).strip() if raw_row[1] else ""
        label        = str(raw_row[2]).strip() if raw_row[2] else ""

        if not series_code or not label:
            log.debug(f"Ligne {row_idx} ignorée (code ou libellé vide) dans {path.name}")
            continue

        # Extraire le préfixe pays depuis le code série
        country_code = series_code[:3].upper() if len(series_code) >= 3 else "ZZZ"
        if country_code not in COUNTRY_PREFIX:
            # Fallback : chercher le pays dans la colonne PAYS
            country_code = _country_name_to_code(country_name)

        indicator_code = series_code[3:] if len(series_code) > 3 else series_code

        # Observations : dépivotter les colonnes de périodes
        observations = {}
        for i, date_str in enumerate(period_dates):
            if date_str is None:
                continue
            col_idx = N_META + i
            raw_val = raw_row[col_idx] if col_idx < len(raw_row) else None
            value = parse_value(raw_val)
            if value is not None:  # on ne stocke pas les NULL explicitement
                observations[date_str] = value

        series_list.append(SeriesRow(
            series_code=series_code,
            indicator_code=indicator_code,
            country_code=country_code,
            label=label,
            unit=str(raw_row[3] or "").strip(),
            magnitude=str(raw_row[4] or "").strip(),
            source=str(raw_row[5] or "").strip(),
            series_type=str(raw_row[6] or "").strip(),
            observation_method=str(raw_row[7] or "").strip(),
            observations=observations,
        ))

    log.info(f"  Parsed {len(series_list)} séries, {sum(len(s.observations) for s in series_list):,} observations")
    return dataset, series_list


def _country_name_to_code(name: str) -> str:
    """Fallback : retrouver le code pays depuis le nom."""
    mapping = {
        "COTE D'IVOIRE": "AAA", "CÔTE D'IVOIRE": "AAA",
        "BENIN": "BBB", "BÉNIN": "BBB",
        "BURKINA FASO": "CCC",
        "MALI": "DDD",
        "NIGER": "HHH",
        "SENEGAL": "KKK", "SÉNÉGAL": "KKK",
        "GUINEE BISSAU": "SSS", "GUINÉE BISSAU": "SSS",
        "TOGO": "TTT",
        "ENSEMBLE UMOA": "ZZZ",
    }
    return mapping.get(name.upper(), "ZZZ")


# ─── Chargement en base ───────────────────────────────────────────────────────

def upsert_dataset(conn: DbAdapter, meta: DatasetMeta) -> int:
    """Insert or update a dataset record. Returns its id."""
    conn.execute("""
        INSERT INTO datasets (code, name, frequency, source_file, first_period, last_period)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
            name         = excluded.name,
            frequency    = excluded.frequency,
            source_file  = excluded.source_file,
            first_period = MIN(datasets.first_period, excluded.first_period),
            last_period  = MAX(datasets.last_period, excluded.last_period),
            updated_at   = datetime('now')
    """, (meta.code, meta.name, meta.frequency, meta.source_file,
          meta.first_period, meta.last_period))

    row = conn.execute("SELECT id FROM datasets WHERE code = ?", (meta.code,)).fetchone()
    return row[0]


def get_country_id(conn: DbAdapter, country_code: str) -> Optional[int]:
    row = conn.execute("SELECT id FROM countries WHERE code = ?", (country_code,)).fetchone()
    return row[0] if row else None


def upsert_series(conn: DbAdapter, s: SeriesRow,
                  dataset_id: int, country_id: int) -> int:
    """Insert or update a series record. Returns its id."""
    obs = s.observations
    first_obs = min(obs.keys()) if obs else None
    last_obs  = max(obs.keys()) if obs else None
    nb_obs    = len(obs)

    conn.execute("""
        INSERT INTO series
            (series_code, indicator_code, dataset_id, country_id, label,
             unit, magnitude, source, series_type, observation_method,
             first_observation, last_observation, nb_observations)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(series_code) DO UPDATE SET
            label              = excluded.label,
            unit               = excluded.unit,
            magnitude          = excluded.magnitude,
            source             = excluded.source,
            series_type        = excluded.series_type,
            observation_method = excluded.observation_method,
            first_observation  = MIN(series.first_observation, excluded.first_observation),
            last_observation   = MAX(series.last_observation, excluded.last_observation),
            nb_observations    = excluded.nb_observations,
            updated_at         = datetime('now')
    """, (s.series_code, s.indicator_code, dataset_id, country_id, s.label,
          s.unit, s.magnitude, s.source, s.series_type, s.observation_method,
          first_obs, last_obs, nb_obs))

    row = conn.execute("SELECT id FROM series WHERE series_code = ?",
                       (s.series_code,)).fetchone()
    return row[0]


def load_observations(conn: DbAdapter, series_id: int,
                      observations: dict, stats: ImportStats) -> None:
    """
    Batch-upsert all observations for a series in a single query.

    For PostgreSQL, uses psycopg2.extras.execute_values — one round-trip
    for the entire series instead of one per observation.
    For SQLite, uses executemany with ON CONFLICT upsert.

    is_revised is set automatically when an existing value changes.
    """
    if not observations:
        return

    rows = [(series_id, date_str, value) for date_str, value in observations.items()]

    if conn._mode == "postgres":
        from psycopg2.extras import execute_values
        sql = """
            INSERT INTO observations (series_id, date, value)
            VALUES %s
            ON CONFLICT (series_id, date) DO UPDATE SET
                value      = EXCLUDED.value,
                is_revised = (observations.value IS DISTINCT FROM EXCLUDED.value)
            WHERE observations.value IS DISTINCT FROM EXCLUDED.value
        """
        cur = conn._conn.cursor()
        execute_values(cur, sql, rows)
    else:
        sql = """
            INSERT INTO observations (series_id, date, value)
            VALUES (?, ?, ?)
            ON CONFLICT (series_id, date) DO UPDATE SET
                value      = excluded.value,
                is_revised = (observations.value IS NOT excluded.value)
            WHERE observations.value IS NOT excluded.value
        """
        conn._conn.executemany(sql, rows)

    # stats are approximate (granular tracking requires RETURNING, adds overhead)
    stats.obs_inserted += len(rows)


def load_file(conn: DbAdapter, path: Path,
              dry_run: bool = False) -> ImportStats:
    """
    Load a full Excel file into the database.
    Returns import statistics.
    """
    started_at = datetime.now().isoformat()
    file_hash = file_sha256(path)
    dataset_code = infer_dataset_code(path.name)

    stats = ImportStats(
        dataset_code=dataset_code,
        source_file=path.name,
        file_hash=file_hash,
    )

    try:
        dataset_meta, series_list = parse_excel_file(path)
        stats.series_seen = len(series_list)

        if dry_run:
            log.info(f"  [DRY-RUN] {len(series_list)} séries, pas d'écriture en base.")
            return stats

        dataset_id = upsert_dataset(conn, dataset_meta)

        for s in series_list:
            country_id = get_country_id(conn, s.country_code)
            if country_id is None:
                log.warning(f"  Pays inconnu '{s.country_code}' pour série '{s.series_code}' — ignoré")
                continue

            series_id = upsert_series(conn, s, dataset_id, country_id)
            load_observations(conn, series_id, s.observations, stats)

        conn.commit()

        # Record successful import
        conn.execute("""
            INSERT INTO import_log
                (dataset_code, source_file, file_hash, rows_inserted,
                 rows_updated, rows_skipped, status, started_at)
            VALUES (?,?,?,?,?,?,'success',?)
        """, (dataset_code, path.name, file_hash,
              stats.obs_inserted, stats.obs_updated, stats.obs_skipped,
              started_at))
        conn.commit()

    except Exception as e:
        conn.rollback()
        stats.errors.append(str(e))
        log.error(f"  ERREUR lors du chargement de {path.name}: {e}")

        conn.execute("""
            INSERT INTO import_log
                (dataset_code, source_file, file_hash, status, error_message, started_at)
            VALUES (?,?,?,'failed',?,?)
        """, (dataset_code, path.name, file_hash, str(e), started_at))
        conn.commit()

    return stats


# ─── Connection factory ───────────────────────────────────────────────────────

def connect(db_url: str = "", db_path: str = "bceao.db") -> DbAdapter:
    """
    Open a database connection and return a DbAdapter.

    Priority:
      1. db_url starts with postgresql:// or postgres://  → PostgreSQL
      2. db_url starts with sqlite:///                    → SQLite at that path
      3. db_path argument                                 → SQLite at db_path
    """
    if db_url.startswith(("postgresql://", "postgres://")):
        try:
            import psycopg2
        except ImportError:
            log.error("psycopg2-binary is required for PostgreSQL. "
                      "Install it with: pip install psycopg2-binary")
            raise SystemExit(1)
        db_url = db_url.replace("postgres://", "postgresql://", 1)
        raw_conn = psycopg2.connect(db_url)
        raw_conn.autocommit = False
        log.info(f"Connected to PostgreSQL: {db_url.split('@')[-1]}")
        return DbAdapter(raw_conn, "postgres")

    if db_url.startswith("sqlite:///"):
        db_path = db_url.removeprefix("sqlite:///")

    import sqlite3
    raw_conn = sqlite3.connect(db_path)
    raw_conn.execute("PRAGMA journal_mode=WAL")
    raw_conn.execute("PRAGMA foreign_keys=ON")
    raw_conn.execute("PRAGMA synchronous=NORMAL")
    log.info(f"Connected to SQLite: {Path(db_path).resolve()}")
    return DbAdapter(raw_conn, "sqlite")


# ─── Entry point ──────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="ETL: BCEAO Excel files → SQLite or PostgreSQL"
    )
    parser.add_argument("--data-dir", default="data",
                        help="Directory containing .xlsx files (default: data/)")
    parser.add_argument("--db-path", default="bceao.db",
                        help="SQLite path (default: bceao.db). Ignored if DATABASE_URL is set.")
    parser.add_argument("--file", default=None,
                        help="Process a single file (filename inside --data-dir)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Parse files without writing to the database")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)

    if not data_dir.exists():
        log.error(f"Directory not found: {data_dir}")
        raise SystemExit(1)

    # File selection
    if args.file:
        files = [data_dir / args.file]
        if not files[0].exists():
            log.error(f"File not found: {files[0]}")
            raise SystemExit(1)
    else:
        files = sorted(data_dir.glob("*.xlsx"))

    if not files:
        log.warning("No .xlsx files found.")
        raise SystemExit(0)

    log.info(f"Files to process : {len(files)}")
    log.info(f"Dry-run          : {args.dry_run}")
    log.info("─" * 60)

    db_url = os.environ.get("DATABASE_URL", "")
    conn = connect(db_url=db_url, db_path=args.db_path)

    total_obs_inserted = 0
    total_obs_updated  = 0
    total_series       = 0
    errors             = []

    for i, path in enumerate(files, 1):
        log.info(f"[{i}/{len(files)}] {path.name}")
        stats = load_file(conn, path, dry_run=args.dry_run)

        total_series       += stats.series_seen
        total_obs_inserted += stats.obs_inserted
        total_obs_updated  += stats.obs_updated

        if stats.errors:
            errors.append((path.name, stats.errors))
        else:
            log.info(
                f"  ✓ {stats.series_seen} series | "
                f"+{stats.obs_inserted:,} inserted | "
                f"~{stats.obs_updated:,} revised | "
                f"={stats.obs_skipped:,} unchanged"
            )

    conn.close()

    log.info("─" * 60)
    log.info("DONE")
    log.info(f"  Series processed    : {total_series:,}")
    log.info(f"  Observations added  : {total_obs_inserted:,}")
    log.info(f"  Revisions detected  : {total_obs_updated:,}")
    if errors:
        log.warning(f"  Files with errors   : {len(errors)}")
        for fname, errs in errors:
            log.warning(f"    {fname}: {errs[0]}")


if __name__ == "__main__":
    main()
