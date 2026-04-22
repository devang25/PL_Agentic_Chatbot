"""PortfolioAgent — routes questions to tools via Gemini function calling."""

import logging
import sqlite3
from collections import OrderedDict
from typing import Optional

_CACHE_MAX = 128

from google import genai
from google.genai import types

from .config import DB_PATH, GEMINI_API_KEY, GEMINI_MODEL
from .prompts import build_system_prompt, narrate_prompt
from .tools import (
    ExposureCalculatorTool,
    EXPOSURE_FN_DECLARATION,
    SqlTool,
    SQL_FN_DECLARATION,
)


def _gemini_error_message(exc: Exception) -> str:
    """Return a user-friendly message based on the Gemini API error type."""
    msg = str(exc).lower()
    if any(k in msg for k in ("quota", "resource_exhausted", "429", "rate limit", "too many requests")):
        return (
            "The AI service is currently overloaded or your API quota has been reached. "
            "Please wait a moment and try again."
        )
    if any(k in msg for k in ("unavailable", "503", "overloaded")):
        return "The AI service is temporarily unavailable. Please try again in a few seconds."
    if any(k in msg for k in ("timeout", "deadline_exceeded", "timed out")):
        return "The request timed out. Please try again."
    if any(k in msg for k in ("invalid api key", "api_key", "unauthenticated", "401", "403")):
        return "Invalid or missing Gemini API key. Please check your .env configuration."
    return "The AI service returned an unexpected error. Please try again shortly."


log = logging.getLogger(__name__)

# Single Tool object combining both function declarations
_TOOLS = [
    types.Tool(function_declarations=[SQL_FN_DECLARATION, EXPOSURE_FN_DECLARATION])
]


class PortfolioAgent:
    """
    AI agent that answers natural-language portfolio questions.

    Flow per question
    -----------------
    Turn 1  Gemini selects a tool and (for SQL) writes the query.
    Tool    We execute locally: run SQL or compute sector exposures.
    Turn 2  Gemini rewrites the raw result as a plain-English answer.

    Post-call introspection (useful for evaluation)
    -----------------------------------------------
    last_tool   — 'execute_sql' | 'exposure_calculator'
    last_sql    — the SQL string executed (execute_sql only)
    last_args   — raw args dict from the Gemini function call
    """

    def __init__(self):
        if not GEMINI_API_KEY:
            raise EnvironmentError(
                "GEMINI_API_KEY is not set. Add it to your .env file.\n"
                "Get a key at https://ai.google.dev/gemini-api/docs"
            )
        self.client        = genai.Client(api_key=GEMINI_API_KEY)
        self.conn          = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.sql_tool      = SqlTool(self.conn)
        self.exposure_tool = ExposureCalculatorTool(self.conn)

        # Build system prompt with exact portfolio names from DB
        portfolio_names = [
            row[0] for row in
            self.conn.execute("SELECT portfolio_name FROM portfolios ORDER BY portfolio_name").fetchall()
        ]
        self._system_prompt = build_system_prompt(portfolio_names)
        log.info("Loaded %d portfolios into system prompt: %s", len(portfolio_names), portfolio_names)

        self.last_tool: Optional[str]  = None
        self.last_sql:  Optional[str]  = None
        self.last_args: Optional[dict] = None

        self._result_cache: OrderedDict[str, tuple] = OrderedDict()

    # ── Public API ────────────────────────────────────────────────────────────

    def answer_question(self, question: str) -> str:
        self.last_tool = self.last_sql = self.last_args = None
        self._api_error: Optional[str] = None

        cache_key = " ".join(question.strip().lower().split())
        if cache_key in self._result_cache:
            self._result_cache.move_to_end(cache_key)
            answer, self.last_tool, self.last_sql, self.last_args = self._result_cache[cache_key]
            log.info("Cache hit: %s", cache_key)
            return answer

        log.info("─" * 60)
        log.info("Q: %s", question)

        # Turn 1 — tool selection
        log.info("[Turn 1] Asking Gemini to select a tool...")
        fn_call = self._select_tool(question)
        if fn_call is None:
            log.warning("[Turn 1] No tool selected — returning error.")
            return self._api_error or "I wasn't able to determine how to answer that question."

        self.last_tool = fn_call.name
        self.last_args = dict(fn_call.args)
        log.info("[Turn 1] Tool selected: %s | Args: %s", self.last_tool, self.last_args)

        # Execute tool → raw result string
        log.info("[Tool]   Executing %s...", self.last_tool)
        raw = self._dispatch(fn_call)
        log.info("[Tool]   Raw output (%d chars):\n%s", len(raw), raw)

        # Turn 2 — natural-language narration
        log.info("[Turn 2] Asking Gemini to narrate the result...")
        answer = self._narrate(question, raw)
        log.info("[Turn 2] Final answer:\n%s", answer)
        log.info("─" * 60)

        self._result_cache[cache_key] = (answer, self.last_tool, self.last_sql, self.last_args)
        if len(self._result_cache) > _CACHE_MAX:
            self._result_cache.popitem(last=False)

        return answer

    # ── Private helpers ───────────────────────────────────────────────────────

    def _select_tool(self, question: str) -> Optional[types.FunctionCall]:
        """Call Gemini to pick a tool (and write SQL if needed)."""
        try:
            response = self.client.models.generate_content(
                model=GEMINI_MODEL,
                contents=question,
                config=types.GenerateContentConfig(
                    system_instruction=self._system_prompt,
                    tools=_TOOLS,
                ),
            )
        except Exception as exc:
            log.error("[Turn 1] Gemini error: %s", exc)
            self._api_error = _gemini_error_message(exc)
            return None

        for part in response.candidates[0].content.parts:
            if getattr(part, "function_call", None):
                return part.function_call
        log.warning("[Turn 1] Gemini returned no function_call in response.")
        return None

    def _dispatch(self, fn_call: types.FunctionCall) -> str:
        """Run the chosen tool and return its raw formatted output."""
        if fn_call.name == "execute_sql":
            sql = fn_call.args["query"].strip()
            self.last_sql = sql
            log.info("[Tool]   SQL:\n%s", sql)
            try:
                rows, cols = self.sql_tool.execute(sql)
                log.info("[Tool]   SQL returned %d row(s), %d col(s).", len(rows), len(cols))
                return self.sql_tool.format(rows, cols)
            except Exception as exc:
                log.error("[Tool]   SQL execution error: %s | SQL: %s", exc, sql)
                return "I wasn't able to retrieve that data. Please try rephrasing your question."

        if fn_call.name == "exposure_calculator":
            portfolio_name = fn_call.args["portfolio_name"]
            log.info("[Tool]   Gemini requested portfolio: '%s'", portfolio_name)
            exposures = self.exposure_tool.calculate(portfolio_name)
            display_name = self.exposure_tool.resolved_name or portfolio_name
            if self.exposure_tool.resolved_name and self.exposure_tool.resolved_name != portfolio_name:
                log.info("[Tool]   Resolved '%s' → '%s'", portfolio_name, display_name)
            if not exposures:
                log.warning("[Tool]   No equity holdings found for '%s'.", display_name)
            else:
                log.info("[Tool]   Found %d sectors for '%s'.", len(exposures), display_name)
            return self.exposure_tool.format(exposures, display_name)

        log.warning("[Tool]   Unknown tool requested: %s", fn_call.name)
        return f"Unknown tool: {fn_call.name}"

    def _narrate(self, question: str, data: str) -> str:
        """Ask Gemini to turn raw tool output into a natural-language answer."""
        try:
            resp = self.client.models.generate_content(
                model=GEMINI_MODEL,
                contents=narrate_prompt(question, data),
            )
            return resp.text.strip()
        except Exception as exc:
            log.warning("[Turn 2] Narration failed: %s", exc)
            overload_msg = _gemini_error_message(exc)
            if any(k in str(exc).lower() for k in ("quota", "resource_exhausted", "429", "unavailable", "503")):
                return overload_msg
            return data

    # ── Resource management ───────────────────────────────────────────────────

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
