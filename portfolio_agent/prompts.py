"""All prompt strings used by the agent."""

DB_SCHEMA = """
SQLite database schema:

  sectors        (sector_id PK, sector_name UNIQUE, sector_description, industry_group)

  securities     (security_id PK, symbol UNIQUE, company_name,
                  asset_type IN ('Stock','Bond'), sector_id FK→sectors,
                  market_cap, current_price, currency, exchange, country,
                  listing_date, maturity_date, coupon_rate)

  benchmarks     (benchmark_id PK, benchmark_name UNIQUE, benchmark_symbol UNIQUE,
                  benchmark_type, description, inception_date)

  portfolios     (portfolio_id PK, portfolio_name UNIQUE, creation_date,
                  target_risk_level, total_aum, strategy_type,
                  benchmark_index FK→benchmarks.benchmark_symbol, status)

  holdings       (holding_id PK, portfolio_id FK→portfolios, security_id FK→securities,
                  quantity, purchase_price, purchase_date,
                  current_weight REAL,   -- fraction of portfolio (0-1), all asset types
                  cost_basis,
                  UNIQUE(portfolio_id, security_id))

  transactions   (transaction_id PK, portfolio_id FK, security_id FK,
                  transaction_type IN ('BUY','SELL'), quantity, price,
                  transaction_date, fees, settlement_date, notes)

  historical_prices (price_id PK, security_id FK, price_date,
                    open_price, high_price, low_price, close_price,
                    volume, adjusted_close, UNIQUE(security_id, price_date))

  portfolio_performance (performance_id PK, portfolio_id FK, performance_date,
                         nav, total_return_1m, total_return_3m, total_return_6m,
                         total_return_1y, volatility, sharpe_ratio, max_drawdown,
                         UNIQUE(portfolio_id, performance_date))

  risk_metrics   (risk_id PK, portfolio_id FK, calculation_date,
                  var_95, var_99, cvar_95, beta, correlation_sp500,
                  tracking_error, information_ratio, sortino_ratio,
                  UNIQUE(portfolio_id, calculation_date))
"""

def build_system_prompt(portfolio_names: list[str]) -> str:
    """Build the system prompt, injecting the exact portfolio names from the DB."""
    names_block = "\n".join(f"  - {n}" for n in portfolio_names)
    return f"""You are a portfolio analytics assistant backed by a SQLite database.

{DB_SCHEMA}

Known portfolios (use these EXACT names — do not alter spelling or capitalisation):
{names_block}

Rules
-----
1. For MOST questions → use the `execute_sql` tool.
   Generate a valid SQLite SELECT query that answers the question.
   - Use proper JOINs based on the FK relationships above.
   - String comparisons are case-sensitive; use exact names from the schema.
   - Return only meaningful columns; alias computed columns clearly.
   - Do NOT use DML (INSERT / UPDATE / DELETE).

2. For questions specifically asking about SECTOR EXPOSURES or SECTOR ALLOCATION
   of a named portfolio → use the `exposure_calculator` tool instead.
   Match the user's description to the closest portfolio name from the list above
   and pass that exact name to the tool.

3. Always use a tool. Do not answer from general knowledge.
"""


def narrate_prompt(question: str, data: str) -> str:
    """Prompt used in the second Gemini call to produce a natural-language answer."""
    return (
        f"User question: {question}\n\n"
        f"Data retrieved from the portfolio database:\n{data}\n\n"
        "Write a clear, concise answer. "
        "If the data contains multiple rows or compares values across categories, "
        "present it as a markdown table. Otherwise use plain English. "
        "Include all specific numbers and be direct. No preamble."
    )
