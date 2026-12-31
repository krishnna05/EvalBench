"""EvalBench public analytics entry point."""

import os
from pathlib import Path

import streamlit as st

from evalbench import __version__
from evalbench.services.leaderboard import METRICS, export_csv, ranking, workloads
from evalbench.services.operations import age_label, checked
from evalbench.services.overview import load_release
from evalbench.services.reports import benchmark_report, budget_report
from evalbench.views.reports import download

MARK = Path(__file__).resolve().parent / "dashboard" / "assets" / "mark.svg"
PUBLIC = MARK.parents[1] / "overview.json"
REPO = "https://github.com/krishnna05/EvalBench"


def dollars(value):
    return f"${value:,.4f}" if value >= 1e-4 else f"${value:.3g}"


def planner(release, active):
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
    st.caption("These budget targets use your inputs and exclude provider rates.")
    if st.toggle("Compare model costs", key="compare_costs"):
        from evalbench.views.costs import render

        render(
            MARK.parents[2] / "configs" / "pricing.toml", release, budget, volume, days, active
        )
    elif active:
        download("budget", budget_report, budget, volume, days)
    return budget, count, per_thousand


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
            color="blue",
        )
        st.subheader("Model performance", anchor=False)
        if release:
            models = len({r.identity for r in release.rows})
            tasks = len({r.task for r in release.rows})
            st.write(f"Model versions **{models}** · Tasks **{tasks}**")
            latest = max(r.collected for r in release.rows)
            st.caption(f"{release.version} · Published {release.published}")
            st.caption(f"Latest collection {latest} · {age_label(latest)}")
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


def benchmarks(release, error, limit, active):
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
    if active:
        download("benchmark", benchmark_report, release, row, prior, limit)


def interval(row):
    if row.quality_low is None:
        return "—"
    return f"{percent(row.quality_low)} – {percent(row.quality_high)}"


def milliseconds(value):
    return "—" if value is None else f"{value:,.1f} ms"


def comparison_card(row):
    st.caption(f"{row.provider} · {row.revision} · {row.collected}")
    st.markdown(f"**{row.task}**")
    st.progress(row.scored / row.scheduled, text=f"{row.scored:,} of {row.scheduled:,} scored")
    st.metric("Quality", percent(row.quality))
    st.caption(f"95% interval  {interval(row)}")
    st.metric("Reliability", percent(row.reliability))
    st.caption(f"{row.succeeded:,} successes in {row.issued:,} confirmed requests")
    st.metric("Median latency", milliseconds(row.median_ms))
    st.caption(f"P95  {milliseconds(row.p95_ms)}")
    st.metric(
        "Cost per 1,000", dollars(row.usd_per_1000) if row.usd_per_1000 is not None else "—"
    )
    st.caption(f"Price version  {row.price_version or '—'}")


def leaderboard(release, error):
    st.header("Model leaderboard", anchor=False)
    if error:
        st.error("Release verification failed. Rankings are unavailable.")
        return
    if release is None:
        st.info("Rankings will appear when reviewed model results are published.")
        st.write(
            "Compare models on the same prompts and see how quality, response time, "
            "reliability and cost differ for your task."
        )
        st.button("See how scores work", on_click=navigate, args=("Methodology",))
        return
    st.caption(
        f"{release.version} · Published {release.published} · Latest result per model version"
    )
    left, right = st.columns(2)
    task = left.selectbox("Benchmark task", sorted({r.task for r in release.rows}))
    metric = right.selectbox("Rank by", list(METRICS))
    groups = workloads(release, task)
    index = 0
    if len(groups) > 1:
        labels = [
            f"{i + 1}. {g[0].source} · {g[0].conditions} · {g[0].prompts} prompts "
            f"· {len(g)} models"
            for i, g in enumerate(groups)
        ]
        index = labels.index(st.selectbox("Matched workload", labels))
    group = groups[index]
    sample = group[0]
    st.caption(
        f"{sample.prompts:,} prompts · {sample.source} · {sample.scorer} · "
        f"{sample.conditions} · {sample.workload_sha256[:12]}"
    )
    providers = sorted({r.provider for r in group})
    selected = []
    if len(providers) > 1:
        selected = st.multiselect("Providers", providers, placeholder="All providers")
        if selected:
            group = [r for r in group if r.provider in selected]
    ranked = ranking(group, metric)
    if len({r.price_version for r in group if r.usd_per_1000 is not None}) > 1:
        st.warning("Price versions differ. Costs are shown without a cost ranking.")
    st.dataframe(
        [
            {
                "Rank": rank,
                "Model": r.model,
                "Provider": r.provider,
                "Revision": r.revision,
                "Task": r.task,
                "Quality": r.quality,
                "95% interval": interval(r),
                "Reliability": r.reliability,
                "Median (ms)": r.median_ms,
                "P95 (ms)": r.p95_ms,
                "USD / 1,000": r.usd_per_1000,
                "Prompts": r.prompts,
                "Scored": r.scored,
                "Scheduled": r.scheduled,
                "Confirmed": r.issued,
                "Succeeded": r.succeeded,
                "Collected": r.collected,
                "Price version": r.price_version,
            }
            for rank, r in ranked
        ],
        hide_index=True,
        alt=f"Models ranked by {metric} for the selected workload",
        column_config={
            "Rank": st.column_config.NumberColumn(format="%d"),
            "Quality": st.column_config.NumberColumn(format="percent"),
            "Reliability": st.column_config.NumberColumn(format="percent"),
        },
    )
    st.caption(
        "Equal values share a rank. Missing values stay unranked. Quality requires "
        "full scoring and reliability requires all requests to be confirmed."
    )
    try:
        csv_data = export_csv(release, metric, ranked, selected)
    except ValueError:
        st.warning("Narrow the provider selection to download a smaller report.")
    else:
        st.download_button(
            "Download rankings",
            csv_data,
            file_name="evalbench-rankings.csv",
            mime="text/csv",
            on_click="ignore",
        )
    if len(group) < 2:
        st.info("Select at least two matching model versions to compare results.")
        return
    st.subheader("Side by side", anchor=False)
    first, second = st.columns(2, border=True)
    choices = {r.identity: r for _, r in ranked}
    with first:
        a = st.selectbox("First model", list(choices), format_func=" · ".join)
        comparison_card(choices[a])
    with second:
        b = st.selectbox("Second model", [k for k in choices if k != a], format_func=" · ".join)
        comparison_card(choices[b])
    with st.expander("Paired statistics", key="paired_stats", on_change="rerun") as stats:
        if stats.open:
            from evalbench.views.lab import render

            render(PUBLIC.parent, release, error, (choices[a], choices[b]))


def methodology(release, error):
    st.header("Methodology and reports", anchor=False)
    if error:
        st.error("Overview verification failed. Benchmark evidence is unavailable.")
    elif release is None:
        st.info("Only planning scenarios are available. No benchmark release is approved.")
    else:
        st.caption(f"Release {release.version} · Published {release.published}")
        with st.expander("Collection details"):
            st.dataframe(
                [
                    {
                        "Task": r.task,
                        "Provider": r.provider,
                        "Model": r.model,
                        "Revision": r.revision,
                        "Collected": r.collected,
                        "Conditions": r.conditions,
                        "Source": r.source,
                        "Scorer": r.scorer,
                        "Price version": r.price_version,
                        "Workload SHA-256": r.workload_sha256,
                    }
                    for r in release.rows
                ],
                hide_index=True,
                alt="Collection dates, conditions and sources for reviewed results",
            )
    st.write(
        "Download a report from the view you want to reproduce. "
        "The planner includes your scenario inputs. The leaderboard uses CSV."
    )
    guide, failed = checked(
        "methodology", (MARK.parents[2] / "METHODOLOGY.md").read_text, "utf-8"
    )
    if failed or not guide or not guide.startswith("# EvalBench methodology\n"):
        st.warning("The guide is unavailable. Retry after restoring METHODOLOGY.md.")
        st.button("Retry guide")
        return
    intro, *sections = guide.split("\n## ")
    st.markdown(intro.split("\n", 1)[1])
    for section in sections:
        title, body = section.split("\n", 1)
        with st.expander(title):
            st.markdown(body)
    st.download_button(
        "Download methodology",
        guide,
        file_name="METHODOLOGY.md",
        mime="text/markdown",
        on_click="ignore",
    )


def main():
    st.set_page_config(page_title="EvalBench", page_icon=str(MARK), layout="centered")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.image(str(MARK), width=44, alt="")
        st.title("EvalBench", anchor=False)
        st.badge("Public preview", color="blue")
    overview, plan, guide, results, board, explore, lab, forecasts, methods = st.tabs(
        [
            "Home",
            "Budget planner",
            "Recommendations",
            "Benchmarks",
            "Leaderboard",
            "Explorer",
            "Statistical lab",
            "Predictions",
            "Methodology",
        ],
        key="section",
        on_change="rerun",
    )
    release, error = checked("overview", load_release, PUBLIC)
    if error:
        st.warning("Benchmark data failed verification. The budget planner still works.")
        st.button("Retry verification")
    with plan:
        budget, count, limit = planner(release, plan.open)
        st.button("Find a model", on_click=navigate, args=("Recommendations",))
    if guide.open:
        from evalbench.views.recommendations import render as render_recommendations

        with guide:
            render_recommendations(release, error, budget, count, navigate)
    with overview:
        home(release, error, count, limit)
    with results:
        benchmarks(release, error, limit, results.open)
    if board.open:
        with board:
            leaderboard(release, error)
    if explore.open:
        from evalbench.views.explorer import explorer

        with explore:
            explorer(PUBLIC.parent, release, error)
    if lab.open:
        from evalbench.views.lab import render

        with lab:
            render(PUBLIC.parent, release, error)
    if forecasts.open:
        from evalbench.views.predictions import render as render_predictions

        with forecasts:
            render_predictions(PUBLIC.parent, release, error)
    if methods.open:
        with methods:
            methodology(release, error)
    st.divider()
    if os.getenv("EVALBENCH_LIVE", "").strip().lower() not in ("", "0", "false", "off"):
        st.warning("Live mode is unsupported and remains disabled. Remove EVALBENCH_LIVE.")
    st.caption("Offline calculations · Live provider requests disabled")
    st.caption(f"EvalBench v{__version__}")
    st.link_button("View on GitHub", REPO)


if __name__ == "__main__":
    main()
