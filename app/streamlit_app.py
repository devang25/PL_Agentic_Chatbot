"""
Portfolio Analytics Agent — Streamlit frontend.

Run from project root:
    streamlit run app/streamlit_app.py
"""

import logging
import sqlite3
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

# Allow imports from project root when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    force=True,  # override any existing config (e.g. Streamlit's default)
)

from portfolio_agent import PortfolioAgent
from portfolio_agent.config import DB_PATH
from portfolio_agent.tools import ExposureCalculatorTool

# ── Page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Portfolio Analytics Agent",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────

st.markdown(
    """
    <style>
        .tool-badge {
            display: inline-block;
            padding: 2px 10px;
            border-radius: 12px;
            font-size: 0.75rem;
            font-weight: 600;
            margin-top: 6px;
        }
        .badge-sql      { background: #e8f4fd; color: #1565c0; }
        .badge-exposure { background: #e8f5e9; color: #2e7d32; }
        .stChatMessage  { border-radius: 12px; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Cached data helpers ───────────────────────────────────────────────────────

@st.cache_resource(show_spinner=False)
def get_agent() -> PortfolioAgent:
    return PortfolioAgent()


def exposure_chart(portfolio_name: str) -> alt.Chart | None:
    conn = sqlite3.connect(DB_PATH)
    exposures = ExposureCalculatorTool(conn).calculate(portfolio_name)
    conn.close()
    if not exposures:
        return None
    df = pd.DataFrame(exposures.items(), columns=["Sector", "Exposure"])
    return (
        alt.Chart(df)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("Exposure:Q", title="Exposure (%)", scale=alt.Scale(domain=[0, 100])),
            y=alt.Y("Sector:N", sort="-x", title=""),
            color=alt.Color(
                "Sector:N",
                scale=alt.Scale(scheme="tableau10"),
                legend=None,
            ),
            tooltip=[
                alt.Tooltip("Sector:N"),
                alt.Tooltip("Exposure:Q", format=".2f", title="Exposure (%)"),
            ],
        )
        .properties(height=max(180, len(exposures) * 36), title=f"Sector Exposure — {portfolio_name}")
    )


# ── Example questions ─────────────────────────────────────────────────────────

EXAMPLES = [
    "How many portfolios do we have in total?",
    "What are the names of all active portfolios?",
    "What are the sector exposures for the Tech Innovation Fund?",
    "Calculate sector exposure for the International Equity Fund",
    "Show the top 5 holdings by cost basis in the Growth Equity Fund",
    "What is the total AUM for high risk portfolios?",
    "Which securities are in the Technology sector?",
    "What is the average price of securities in each sector?",
    "Find portfolios with holdings in more than 5 different sectors",
]

# ── Session state init ────────────────────────────────────────────────────────

if "messages" not in st.session_state:
    st.session_state.messages = []

if "pending" not in st.session_state:
    st.session_state.pending = None

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("## 📊 PL Capital Analytics")
    st.caption("An AI Powered Chatbot")
    st.divider()

    st.markdown("**💡 Frequently Asked Questions**")

    for q in EXAMPLES:
        if st.button(q, key=f"ex_{q}", use_container_width=True):
            st.session_state.pending = q

    st.divider()
    if st.button("🗑 Clear conversation", width="stretch"):
        st.session_state.messages = []
        st.rerun()

# ── Main ──────────────────────────────────────────────────────────────────────

st.markdown("# Portfolio Analytics Agent")
st.caption(
    "Ask anything about your portfolios in plain English — "
    "the agent picks the right tool automatically."
)
st.divider()

# ── Render chat history ───────────────────────────────────────────────────────

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

        if msg["role"] != "assistant":
            continue

        # Tool badge
        tool = msg.get("tool")
        if tool == "execute_sql":
            st.markdown(
                '<span class="tool-badge badge-sql">🔍 SQL Query</span>',
                unsafe_allow_html=True,
            )
        elif tool == "exposure_calculator":
            st.markdown(
                '<span class="tool-badge badge-exposure">📐 Exposure Calculator</span>',
                unsafe_allow_html=True,
            )

        # SQL expander
        if msg.get("sql"):
            with st.expander("View generated SQL", expanded=False):
                st.code(msg["sql"], language="sql")

        # Exposure chart
        if msg.get("exposure_portfolio"):
            chart = exposure_chart(msg["exposure_portfolio"])
            if chart:
                st.altair_chart(chart, width="stretch")

# ── Handle input ──────────────────────────────────────────────────────────────

question = st.chat_input("Ask a question about your portfolios...")

# Sidebar example button overrides chat input
if not question and st.session_state.pending:
    question = st.session_state.pending
    st.session_state.pending = None

if question:
    question = question.strip()
    if not question:
        st.warning("Please enter a question.")
        st.stop()
    if len(question) > 500:
        st.warning("Question is too long — please keep it under 500 characters.")
        st.stop()

    # Show user bubble
    with st.chat_message("user"):
        st.markdown(question)
    st.session_state.messages.append({"role": "user", "content": question})

    # Get agent answer
    try:
        agent = get_agent()
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                answer = agent.answer_question(question)

            st.markdown(answer)

            tool = agent.last_tool

            # Tool badge
            if tool == "execute_sql":
                st.markdown(
                    '<span class="tool-badge badge-sql">🔍 SQL Query</span>',
                    unsafe_allow_html=True,
                )
            elif tool == "exposure_calculator":
                st.markdown(
                    '<span class="tool-badge badge-exposure">📐 Exposure Calculator</span>',
                    unsafe_allow_html=True,
                )

            # SQL expander
            if agent.last_sql:
                with st.expander("View generated SQL", expanded=False):
                    st.code(agent.last_sql, language="sql")

            # Exposure chart (inline)
            exposure_portfolio = None
            if tool == "exposure_calculator" and agent.last_args:
                exposure_portfolio = agent.last_args.get("portfolio_name")
                chart = exposure_chart(exposure_portfolio)
                if chart:
                    st.altair_chart(chart, width="stretch")

        st.session_state.messages.append({
            "role":               "assistant",
            "content":            answer,
            "tool":               tool,
            "sql":                agent.last_sql,
            "exposure_portfolio": exposure_portfolio,
        })

    except EnvironmentError as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error(f"Something went wrong: {exc}")

    st.rerun()
