"""EvalBench public analytics entry point."""

from pathlib import Path

import streamlit as st

from evalbench import __version__

MARK = Path(__file__).resolve().parent / "dashboard" / "assets" / "mark.svg"
REPO = "https://github.com/krishnna05/EvalBench"


def planner():
    st.subheader("What can each request cost?", anchor=False)
    st.write("Set a monthly spending limit and estimate how many requests you’ll send.")
    with st.container(border=True):
        budget_col, volume_col, days_col = st.columns(3)
        budget = budget_col.number_input("Monthly budget (USD)", 0, 10_000_000, 100)
        volume = volume_col.number_input("Requests per day", 1, 100_000_000, 1000)
        days = days_col.number_input("Operating days", 1, 31, 30)
        count = volume * days
        limit = budget / count
        st.divider()
        monthly, single, batch = st.columns(3)
        monthly.metric("Monthly requests", f"{count:,}")
        single.metric(
            "Budget per request", f"${limit:,.6f}" if limit >= 1e-6 else f"${limit:.3g}"
        )
        per_thousand = limit * 1000
        batch.metric(
            "Budget per 1,000",
            f"${per_thousand:,.4f}" if per_thousand >= 1e-4 else f"${per_thousand:.3g}",
        )
    st.caption(
        "Planning scenario only. These values use your inputs and exclude provider rates."
    )


def main():
    st.set_page_config(page_title="EvalBench", page_icon=str(MARK), layout="centered")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.image(str(MARK), width=44)
        st.title("EvalBench", anchor=False)
        st.badge("Public preview", color="blue")
    st.markdown("**Benchmark models. Predict performance. Optimize decisions.**")
    st.write(
        "Start with your workload budget. Once evaluation results are published, "
        "you’ll be able to compare model quality, response time and cost against it."
    )
    plan, results, methods = st.tabs(["Budget planner", "Benchmarks", "Methodology"])
    with plan:
        planner()
    with results:
        st.subheader("Benchmark releases", anchor=False)
        st.info("No validated benchmark snapshot has been published yet.")
        st.caption("Source and collection date will appear with the first release.")
    with methods:
        st.subheader("How the planner works", anchor=False)
        st.markdown(
            "1. Multiply daily requests by operating days to get monthly volume.\n"
            "2. Divide the monthly budget by that volume to find the average amount "
            "available per request.\n"
            "3. Multiply by 1,000 to compare with quotes for larger batches."
        )
        st.write("Displayed amounts are rounded. Actual costs depend on token usage and rates.")
        st.caption("No prompts are sent to model providers. Live evaluation is disabled.")
    st.divider()
    st.caption(f"EvalBench v{__version__}   ·   [View on GitHub]({REPO})")


if __name__ == "__main__":
    main()
