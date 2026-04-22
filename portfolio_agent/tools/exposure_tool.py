"""Exposure calculator tool — computes sector allocation for a portfolio."""

import logging
import sqlite3

from google.genai import types

log = logging.getLogger(__name__)

# ── Tool declaration (registered with Gemini) ─────────────────────────────────
EXPOSURE_FN_DECLARATION = types.FunctionDeclaration(
    name="exposure_calculator",
    description=(
        "Calculate the sector exposure breakdown for a specific named portfolio. "
        "Only equity (Stock) holdings are included; bonds are excluded. "
        "Use ONLY when the user asks about sector exposures or sector allocation."
    ),
    parameters={
        "type": "object",
        "properties": {
            "portfolio_name": {
                "type": "string",
                "description": "Exact name of the portfolio to analyse.",
            }
        },
        "required": ["portfolio_name"],
    },
)


# ── Tool implementation ───────────────────────────────────────────────────────
class ExposureCalculatorTool:
    """Calculates sector exposures using equity holdings only, normalised to 100%."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.resolved_name: str | None = None  # actual DB name used in last calculate()

    def _resolve_portfolio(self, name: str) -> str | None:
        """Return the exact DB portfolio_name via exact → LIKE → word-score fallback."""
        # 1. Exact match
        row = self.conn.execute(
            "SELECT portfolio_name FROM portfolios WHERE portfolio_name = ?",
            (name,),
        ).fetchone()
        if row:
            log.info("[Resolve] Exact match: '%s'", row[0])
            return row[0]

        # 2. Case-insensitive substring match
        row = self.conn.execute(
            "SELECT portfolio_name FROM portfolios WHERE LOWER(portfolio_name) LIKE LOWER(?)",
            (f"%{name}%",),
        ).fetchone()
        if row:
            log.info("[Resolve] LIKE match: '%s' → '%s'", name, row[0])
            return row[0]

        # 3. Word-score fallback — score each portfolio by how many query words appear in its name
        words = [w for w in name.lower().split() if len(w) > 2]
        if not words:
            return None
        all_portfolios = self.conn.execute("SELECT portfolio_name FROM portfolios").fetchall()
        best, best_score = None, 0
        for (pname,) in all_portfolios:
            score = sum(1 for w in words if w in pname.lower())
            if score > best_score:
                best_score, best = score, pname
        if best:
            log.info("[Resolve] Word-score match (%d/%d words): '%s' → '%s'", best_score, len(words), name, best)
        else:
            log.warning("[Resolve] No match found for '%s'", name)
        return best

    def calculate(self, portfolio_name: str) -> dict[str, float]:
        """Return {sector_name: exposure_pct} summing to 100% (equities only)."""
        self.resolved_name = None
        resolved = self._resolve_portfolio(portfolio_name)
        if not resolved:
            return {}
        self.resolved_name = resolved

        rows = self.conn.execute(
            """
            SELECT sec.sector_name, SUM(h.current_weight) AS w
            FROM   holdings     h
            JOIN   portfolios   p   ON p.portfolio_id  = h.portfolio_id
            JOIN   securities   s   ON s.security_id   = h.security_id
            JOIN   sectors      sec ON sec.sector_id   = s.sector_id
            WHERE  p.portfolio_name = ?
              AND  s.asset_type     = 'Stock'
            GROUP  BY sec.sector_name
            ORDER  BY w DESC
            """,
            (resolved,),
        ).fetchall()

        if not rows:
            return {}

        total = sum(w for _, w in rows)
        if total == 0:
            return {}

        return {sector: round((w / total) * 100, 2) for sector, w in rows}

    @staticmethod
    def format(exposures: dict, portfolio_name: str) -> str:
        if not exposures:
            return f"No equity holdings found for portfolio '{portfolio_name}'."
        lines = [
            f"Sector exposures for '{portfolio_name}' (equities only, bonds excluded):"
        ]
        for sector, pct in exposures.items():
            bar = "#" * int(pct / 2)
            lines.append(f"  {sector:<28}  {pct:>6.2f}%  {bar}")
        return "\n".join(lines)
