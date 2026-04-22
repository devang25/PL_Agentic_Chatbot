"""
Database initialisation script.

Usage (from project root):
    python scripts/load_db.py
"""

import logging
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

# Allow imports from project root when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from portfolio_agent.config import DATA_DIR, DB_PATH, SCHEMA_FILE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

TABLE_LOAD_ORDER = [
    "sectors",
    "securities",
    "benchmarks",
    "portfolios",
    "holdings",
    "transactions",
    "historical_prices",
    "portfolio_performance",
    "risk_metrics",
]

_VALID_TABLES = frozenset(TABLE_LOAD_ORDER)


@contextmanager
def open_db(path: str):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def apply_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_FILE.read_text())
    log.info("Schema applied from %s", SCHEMA_FILE)


def load_table(conn: sqlite3.Connection, table: str) -> None:
    if table not in _VALID_TABLES:
        raise ValueError(f"Refusing to load unknown table: {table!r}")

    csv_path = DATA_DIR / f"{table}.csv"
    if not csv_path.exists():
        log.warning("  %-28s not found — skipped", csv_path.name)
        return

    df = pd.read_csv(csv_path, dtype=object).where(lambda x: x.notna(), other=None)
    if df.empty:
        log.warning("  %-28s empty — skipped", csv_path.name)
        return

    schema_cols = {
        row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    unexpected = set(df.columns) - schema_cols
    if unexpected:
        raise ValueError(f"CSV has columns not in schema for {table!r}: {unexpected}")

    cols         = ", ".join(df.columns)  # order matches rows below
    placeholders = ", ".join(["?"] * len(df.columns))
    rows         = [tuple(row) for row in df.itertuples(index=False, name=None)]
    conn.executemany(
        f"INSERT OR IGNORE INTO {table} ({cols}) VALUES ({placeholders})", rows
    )
    log.info("  %-28s %6d rows", table, len(rows))


def setup() -> None:
    db_file = Path(DB_PATH)
    if db_file.exists():
        db_file.unlink()
        log.info("Removed existing database: %s", DB_PATH)

    with open_db(DB_PATH) as conn:
        log.info("Applying schema...")
        apply_schema(conn)
        log.info("Seeding tables...")
        for table in TABLE_LOAD_ORDER:
            load_table(conn, table)

    log.info("Done — database ready at %s", DB_PATH)


if __name__ == "__main__":
    setup()
