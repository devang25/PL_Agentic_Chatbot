"""Centralised configuration loaded from environment / .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Absolute path to project root (two levels up from this file)
ROOT_DIR: Path = Path(__file__).resolve().parent.parent

# ── Gemini ────────────────────────────────────────────────────────────────────
GEMINI_API_KEY: str | None = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# ── Database ──────────────────────────────────────────────────────────────────
_db_env = os.getenv("DB_PATH", "portfolio_database.db")
# Resolve relative paths against the project root so scripts work from any CWD
DB_PATH: str = (
    _db_env if os.path.isabs(_db_env) else str(ROOT_DIR / _db_env)
)

# ── Paths ─────────────────────────────────────────────────────────────────────
DATA_DIR: Path = ROOT_DIR / os.getenv("DATA_DIR", "data")
SCHEMA_FILE: Path = ROOT_DIR / "schema" / "database_schema.sql"
GROUND_TRUTH_FILE: Path = ROOT_DIR / "ground_truth_dataset.json"
