"""
Agent evaluation script — runs all ground-truth questions and reports accuracy.

Usage (from project root):
    python scripts/evaluate.py
    python scripts/evaluate.py --verbose
    python scripts/evaluate.py --out results.json
"""

import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

# Allow imports from project root when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portfolio_agent import PortfolioAgent
from portfolio_agent.config import DB_PATH, GROUND_TRUTH_FILE
from portfolio_agent.tools import ExposureCalculatorTool

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)


# ── Comparison helpers ────────────────────────────────────────────────────────

def _run_sql(conn: sqlite3.Connection, sql: str) -> list:
    return conn.execute(sql).fetchall()


def _normalise(rows: list) -> list:
    """Sort rows and round floats for stable equality checks."""
    def _v(v):
        if isinstance(v, float):
            return round(v, 2)
        try:
            return round(float(v), 2) if "." in str(v) else v
        except (TypeError, ValueError):
            return v

    return sorted([tuple(_v(c) for c in row) for row in rows],
                  key=lambda r: [str(x) for x in r])


# ── Per-type evaluators ───────────────────────────────────────────────────────

def _eval_sql(agent: PortfolioAgent, question: dict, conn: sqlite3.Connection) -> dict:
    q_text      = question["question"]
    gt_sql      = question["ground_truth"]["sql_query"]
    result_type = question["ground_truth"]["expected_result_type"]

    try:
        expected_rows = _run_sql(conn, gt_sql)
    except Exception as exc:
        return {"status": "ERROR", "reason": f"Ground-truth SQL failed: {exc}"}

    answer = agent.answer_question(q_text)

    if agent.last_tool != "execute_sql":
        return {
            "status": "WRONG_TOOL",
            "reason": f"Agent chose '{agent.last_tool}' instead of execute_sql",
            "answer": answer,
        }

    try:
        actual_rows = _run_sql(conn, agent.last_sql)
    except Exception as exc:
        return {
            "status": "FAIL",
            "reason": f"Agent SQL failed: {exc}",
            "agent_sql": agent.last_sql,
            "answer": answer,
        }

    if result_type == "single_value":
        exp = expected_rows[0][0] if expected_rows else None
        act = actual_rows[0][0]   if actual_rows   else None
        try:
            passed = abs(float(exp) - float(act)) < 0.01
        except (TypeError, ValueError):
            passed = str(exp).strip() == str(act).strip()
    else:
        passed = _normalise(expected_rows) == _normalise(actual_rows)

    return {
        "status":        "PASS" if passed else "FAIL",
        "expected_rows": len(expected_rows),
        "actual_rows":   len(actual_rows),
        "agent_sql":     agent.last_sql,
        "answer":        answer,
    }


def _eval_exposure(agent: PortfolioAgent, question: dict, conn: sqlite3.Connection) -> dict:
    q_text             = question["question"]
    expected_portfolio = question["ground_truth"]["parameters"]["portfolio_name"]

    expected_exposures = ExposureCalculatorTool(conn).calculate(expected_portfolio)
    answer             = agent.answer_question(q_text)

    if agent.last_tool != "exposure_calculator":
        return {
            "status": "WRONG_TOOL",
            "reason": f"Agent chose '{agent.last_tool}' instead of exposure_calculator",
            "answer": answer,
        }

    actual_portfolio = agent.last_args.get("portfolio_name", "")
    if actual_portfolio.strip().lower() != expected_portfolio.strip().lower():
        return {
            "status": "FAIL",
            "reason": (
                f"Portfolio mismatch: got '{actual_portfolio}', "
                f"expected '{expected_portfolio}'"
            ),
            "answer": answer,
        }

    actual_exposures = ExposureCalculatorTool(conn).calculate(actual_portfolio)
    passed = set(expected_exposures) == set(actual_exposures) and all(
        abs(expected_exposures[k] - actual_exposures[k]) < 0.1
        for k in expected_exposures
    )

    return {
        "status":           "PASS" if passed else "FAIL",
        "expected_portfolio": expected_portfolio,
        "actual_portfolio":   actual_portfolio,
        "sectors_found":      len(actual_exposures),
        "answer":             answer,
    }


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Portfolio Agent Evaluator")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Show agent answers and generated SQL")
    parser.add_argument("--out", default="evaluation_results.json",
                        help="Output file for detailed JSON results")
    args = parser.parse_args()

    ground_truth = json.loads(GROUND_TRUTH_FILE.read_text())["questions"]
    conn         = sqlite3.connect(DB_PATH)
    agent        = PortfolioAgent()
    results      = []
    counts       = {"PASS": 0, "FAIL": 0, "WRONG_TOOL": 0, "ERROR": 0}
    icons        = {"PASS": "v", "FAIL": "x", "WRONG_TOOL": "!", "ERROR": "?"}

    print(f"\n{'='*70}")
    print(f"  Portfolio Agent Evaluator  |  {len(ground_truth)} questions")
    print(f"{'='*70}\n")

    for q in ground_truth:
        preview = q["question"][:58] + ("..." if len(q["question"]) > 58 else "")
        print(f"Q{q['id']:02d} [{q['difficulty']:6s}]  {preview}")

        if q["type"] == "text2sql":
            result = _eval_sql(agent, q, conn)
        elif q["type"] == "exposure_calculator":
            result = _eval_exposure(agent, q, conn)
        else:
            result = {"status": "ERROR", "reason": f"Unknown type: {q['type']}"}

        status = result["status"]
        counts[status] = counts.get(status, 0) + 1
        icon   = icons.get(status, "?")
        detail = result.get("reason", "")
        print(f"           [{icon}] {status}  {detail}")

        if args.verbose:
            if result.get("agent_sql"):
                print(f"               SQL: {result['agent_sql'][:110]}")
            if result.get("answer"):
                for line in result["answer"].splitlines()[:5]:
                    print(f"               {line}")

        print()
        results.append({"id": q["id"], "type": q["type"], "difficulty": q["difficulty"],
                        **result})

    total  = len(ground_truth)
    passed = counts["PASS"]

    print(f"{'='*70}")
    print(f"  PASS {passed}/{total}  |  FAIL {counts['FAIL']}  |  "
          f"WRONG_TOOL {counts['WRONG_TOOL']}  |  ERROR {counts['ERROR']}")
    print(f"  Accuracy: {passed / total * 100:.1f}%")
    print(f"{'='*70}\n")

    out_path = Path(args.out)
    out_path.write_text(json.dumps(results, indent=2, default=str))
    print(f"Detailed results saved to {out_path}\n")

    conn.close()
    agent.close()


if __name__ == "__main__":
    main()
