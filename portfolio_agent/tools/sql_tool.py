"""SQL execution tool — Gemini writes the query; we run it."""

import re
import sqlite3

from google.genai import types

_SELECT_RE = re.compile(r"^\s*SELECT\b", re.IGNORECASE)
_STRIP_COMMENTS = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.DOTALL)
_MAX_ROWS = 10_000

# ── Tool declaration (registered with Gemini) ─────────────────────────────────
SQL_FN_DECLARATION = types.FunctionDeclaration(
    name="execute_sql",
    description=(
        "Execute a SQLite SELECT query against the portfolio database. "
        "Use for questions about counts, lists, AUM, holdings, transactions, "
        "performance metrics, risk metrics, securities, benchmarks, etc."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A valid SQLite SELECT query that answers the question.",
            }
        },
        "required": ["query"],
    },
)


# ── Tool implementation ───────────────────────────────────────────────────────
class SqlTool:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    @staticmethod
    def _validate(sql: str) -> None:
        """Raise ValueError if sql is not a plain SELECT statement."""
        clean = _STRIP_COMMENTS.sub("", sql).strip()
        if not _SELECT_RE.match(clean):
            raise ValueError("Only SELECT statements are permitted.")

    def execute(self, sql: str) -> tuple[list, list[str]]:
        """Run *sql* and return (rows, column_names)."""
        self._validate(sql)
        cur = self.conn.execute(sql)
        rows = cur.fetchmany(_MAX_ROWS)
        cols = [d[0] for d in cur.description] if cur.description else []
        return rows, cols

    @staticmethod
    def format(rows: list, cols: list[str]) -> str:
        """Render results as a readable plain-text table."""
        if not rows:
            return "No results found."
        if len(rows) == 1 and len(cols) == 1:
            return str(rows[0][0])

        str_rows = [
            [str(v) if v is not None else "NULL" for v in row]
            for row in rows
        ]
        widths = [
            max(len(c), max((len(r[i]) for r in str_rows), default=0))
            for i, c in enumerate(cols)
        ]
        sep = " | "
        header  = sep.join(c.ljust(w) for c, w in zip(cols, widths))
        divider = "-+-".join("-" * w for w in widths)
        body    = [sep.join(v.ljust(w) for v, w in zip(r, widths)) for r in str_rows]
        return "\n".join([header, divider, *body])
