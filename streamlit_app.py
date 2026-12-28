"""EvalBench public analytics entry point."""

from pathlib import Path

import streamlit as st

from evalbench import __version__
from evalbench.services.overview import load_release

MARK = Path(__file__).resolve().parent / "dashboard" / "assets" / "mark.svg"
PUBLIC = MARK.parents[1] / "overview.json"
REPO = "https://github.com/krishnna05/EvalBench"


def dollars(value):
    return f"${value:,.4f}" if value >= 1e-4 else f"${value:.3g}"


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
        batch.metric("Budget per 1,000", dollars(per_thousand))
    st.caption(
        "Planning scenario only. These values use your inputs and exclude provider rates."
    )
    return count, per_thousand


def navigate(label):
    st.session_state["section"] = label


def home(release, error, count, limit):
    st.header("What fits your workload?", anchor=False)
    st.write("Set a spending limit, then check how models perform on your task.")
    budget, results = st.columns(2, border=True)
    with budget:
        st.badge("Your scenario", icon=":material/calculate:", color="blue")
        st.subheader("Request budget", anchor=False)
        st.write(f"**{count:,}** requests per month")
        st.caption(f"Up to {dollars(limit)} per 1,000 requests")
        st.button(
            "Plan your budget",
            icon=":material/arrow_forward:",
            type="primary",
            on_click=navigate,
            args=("Budget planner",),
            width="stretch",
        )
    with results:
        st.badge(
            "Reviewed results" if release else "Release status",
            icon=":material/analytics:",
            color="green" if release else "gray",
        )
        st.subheader("Model performance", anchor=False)
        if release:
            models = len({r.identity for r in release.rows})
            tasks = len({r.task for r in release.rows})
            st.write(f"Model versions **{models}** · Tasks **{tasks}**")
            st.caption(f"{release.version} · Published {release.published}")
        else:
            st.write("Results unavailable" if error else "Awaiting the first release")
            st.caption("Only reviewed benchmark results appear here.")
        st.button(
            "Explore benchmarks",
            icon=":material/arrow_forward:",
            on_click=navigate,
            args=("Benchmarks",),
            width="stretch",
        )


def percent(value):
    return "—" if value is None else f"{value:.1%}"


def benchmarks(release, error, limit):
    st.header("Benchmark overview", anchor=False)
    if error:
        st.error("Release verification failed. Results are hidden until the issue is resolved.")
        return
    if release is None:
        st.info("No validated benchmark snapshot has been published yet.")
        st.write(
            "The first release will show quality, latency and reliability by task "
            "alongside the source, collection date and number of scored requests."
        )
        with st.container(border=True):
            st.markdown("**Your cost target**")
            st.write(
                f"At your planned volume, compare quotes against **{dollars(limit)}** "
                "per 1,000 requests."
            )
            st.button("Adjust budget", on_click=navigate, args=("Budget planner",))
        return
    st.caption(f"Release {release.version} · Published {release.published}")
    left, right = st.columns(2)
    task = left.selectbox("Task", sorted({r.task for r in release.rows}))
    models = sorted({r.identity for r in release.rows if r.task == task})
    model = right.selectbox("Model version", models, format_func=lambda x: " · ".join(x))
    row, prior = release.select(task, model)
    st.caption(
        f"Collected {row.collected} · {row.source} · {row.conditions} · Scorer {row.scorer}"
    )
    quality, speed = st.columns(2)
    reliability, cost = st.columns(2)
    delta = None if prior is None else f"{100 * (row.quality - prior.quality):+.1f} pp"
    quality.metric("Quality", percent(row.quality), delta, border=True)
    speed.metric(
        "Median latency",
        "—" if row.median_ms is None else f"{row.median_ms:,.1f} ms",
        border=True,
    )
    reliability.metric("Reliability", percent(row.reliability), border=True)
    price = row.usd_per_1000
    cost.metric("Cost per 1,000", "—" if price is None else dollars(price), border=True)
    st.subheader("What the results cover", anchor=False)
    st.progress(
        row.scored / row.scheduled, text=f"{row.scored:,} of {row.scheduled:,} requests scored"
    )
    st.write(
        f"{row.prompts:,} distinct prompts · {row.correct:,} correct answers · "
        f"{row.succeeded:,} successful requests out of {row.issued:,} confirmed"
    )
    if prior:
        st.caption(
            f"Quality change in percentage points since {prior.collected} on the same workload."
        )
    else:
        st.caption("No comparable earlier result with full coverage for this selection.")
    if price is None:
        st.caption("No verified price is available for this workload.")
    else:
        relation = "within" if price <= limit else "above"
        st.write(f"The estimated cost is **{relation} your request budget**.")
        st.caption(f"Price version {row.price_version}")


def main():
    st.set_page_config(page_title="EvalBench", page_icon=str(MARK), layout="centered")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.image(str(MARK), width=44)
        st.title("EvalBench", anchor=False)
        st.badge("Public preview", color="blue")
    overview, plan, results, methods = st.tabs(
        ["Home", "Budget planner", "Benchmarks", "Methodology"],
        key="section",
        on_change="rerun",
    )
    try:
        release, error = load_release(PUBLIC), False
    except ValueError:
        release, error = None, True
    with plan:
        count, limit = planner()
    with overview:
        home(release, error, count, limit)
    with results:
        benchmarks(release, error, limit)
    with methods:
        st.subheader("How to read the results", anchor=False)
        st.markdown(
            "- **Quality** is the share of scored requests answered correctly. "
            "Check how many scheduled requests received a score.\n"
            "- **Reliability** counts successes among confirmed requests. "
            "Retries count once per request.\n"
            "- **Median latency** uses the final attempt of successful requests.\n"
            "- **Cost** is an estimate for 1,000 requests at the listed price version. "
            "A dash means the measurement is unavailable.\n"
            "- **Quality changes** compare fully scored runs with the same model version, "
            "task, prompts, repetitions, scorer and conditions."
        )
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
