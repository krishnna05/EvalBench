"""Guided model selection using reviewed workload measurements."""

import streamlit as st

from evalbench.services.leaderboard import workloads
from evalbench.services.recommendations import LATENCY, Preferences, recommend
from evalbench.services.reports import recommendation_report
from evalbench.views.reports import download


def controls(release, budget, count):
    # The planner is a separate tab. Keep preferences when editing monthly volume.
    saved = st.session_state.get("guide_preferences", {})

    def select(container, label, options):
        previous = saved.get(label)
        index = options.index(previous) if previous in options else 0
        answer = container.selectbox(label, options, index=index, key=f"guide_{label}")
        saved[label] = answer
        return answer

    left, right = st.columns(2)
    task = select(left, "Workload task", sorted({r.task for r in release.rows}))
    use_case = select(right, "Use case", list(LATENCY))
    groups = workloads(release, task)
    index = 0
    if len(groups) > 1:
        labels = [
            f"{i + 1}. {g[0].source} · {g[0].conditions} · {g[0].prompts} prompts "
            f"· {len(g)} models"
            for i, g in enumerate(groups)
        ]
        index = labels.index(select(st, "Comparison workload", labels))
    group = groups[index]
    versions = sorted({r.price_version for r in group if r.usd_per_1000 is not None})
    if len(versions) > 1:
        version = select(st, "Pricing basis", versions)
    else:
        version = versions[0] if versions else None
    sample = group[0]
    st.caption(
        f"{sample.prompts:,} prompts · {sample.source} · {sample.conditions} · "
        f"Prices {version or 'unavailable'} · Release {release.version}"
    )
    with st.container(border=True):
        st.markdown("**Requirements**")
        speed, quality, reliability = st.columns(3)
        ceiling = speed.number_input(
            f"{LATENCY[use_case]} limit (ms)",
            1,
            86_400_000,
            saved.get("limit", 2000),
            key="guide_limit",
        )
        floor = quality.number_input(
            "Min. quality (%)", 0, 100, saved.get("floor", 80), key="guide_floor"
        )
        uptime = reliability.number_input(
            "Min. reliability (%)", 0, 100, saved.get("uptime", 95), key="guide_uptime"
        )
        weight = st.slider(
            "Quality weight (%)", 0, 100, saved.get("weight", 50), step=5, key="guide_weight"
        )
        saved.update(limit=ceiling, floor=floor, uptime=uptime, weight=weight)
        st.session_state["guide_preferences"] = saved
        st.caption(
            f"Quality {weight}% · Cost {100 - weight}% · Only models meeting "
            "every requirement are ranked."
        )
    return group, version, Preferences(budget, count, use_case, ceiling, floor, uptime, weight)


def show_results(result, prefs):
    if not result.ranked:
        st.warning(
            "No model meets every requirement. Check the reasons below before "
            "changing your limits."
        )
    else:
        best = result.ranked[0]
        row = best.row
        st.subheader("Best fit", anchor=False)
        st.text(f"{row.model} · {row.provider} · {row.revision}")
        cost, quality, reliability = st.columns(3)
        cost.metric(
            "Estimated monthly",
            f"${best.monthly:,.2f}"
            if best.monthly == 0 or best.monthly >= 0.01
            else f"${best.monthly:.4g}",
        )
        quality.metric("Quality", f"{row.quality:.2%}")
        reliability.metric("Reliability", f"{row.reliability:.2%}")
        st.text(
            f"{LATENCY[prefs.use_case]} latency {prefs.latency(row):g} ms · "
            f"{row.scored:,} scored / {row.scheduled:,} scheduled · {row.collected}"
        )
        st.write(
            f"**{float(best.score):.1%} preference score** with "
            f"{prefs.quality_weight}% weight on quality and "
            f"{100 - prefs.quality_weight}% on remaining budget."
        )
        if len(result.ranked) == 1:
            st.caption("Only one model qualifies for this workload.")
        else:
            runner = result.ranked[1]
            if best.score == runner.score:
                st.caption("The highest score is tied. The table uses the tie rules below.")
            st.text(
                f"Compared with {runner.row.model} ({runner.row.revision}) · "
                f"USD {best.monthly - runner.monthly:+,.2f} per month · "
                f"Quality {float(best.quality - runner.quality) * 100:+.2f} percentage points"
            )
        st.subheader("Cost and quality", anchor=False)
        table = [
            {
                "Model": c.row.model,
                "Provider": c.row.provider,
                "Revision": c.row.revision,
                "Trade-off": "Frontier" if c.row.identity in result.frontier else "Dominated",
                "Monthly USD": float(c.monthly),
                "Quality (%)": float(c.quality) * 100,
                "Score (%)": float(c.score) * 100,
                "Reliability (%)": c.row.reliability * 100,
                f"{LATENCY[prefs.use_case]} (ms)": prefs.latency(c.row),
                "Scored": c.row.scored,
                "Scheduled": c.row.scheduled,
                "Collected": c.row.collected,
            }
            for c in result.ranked
        ]
        if len(table) > 1:
            st.scatter_chart(
                table,
                x="Monthly USD",
                y="Quality (%)",
                color="Trade-off",
                height=240,
                alt="Quality versus monthly cost for eligible models",
            )
        st.caption(
            "A frontier model has no qualifying rival with equal or better quality "
            "at equal or lower cost and a strict improvement on at least one."
        )
        st.dataframe(table, hide_index=True, alt="Eligible models and their trade-offs")
    if result.excluded:
        st.subheader("Excluded models", anchor=False)
        st.dataframe(
            [
                {
                    "Model": r.model,
                    "Provider": r.provider,
                    "Revision": r.revision,
                    "Reasons": " · ".join(reasons),
                }
                for r, reasons in result.excluded
            ],
            hide_index=True,
            alt="Models that missed a requirement and the reasons for exclusion",
        )


def render(release, error, budget, count, navigate):
    st.header("Find a model", anchor=False)
    st.caption("Use your budget and measured task results to narrow the options.")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.text(f"USD {budget:,} per month · {count:,} requests")
        st.button("Edit workload", on_click=navigate, args=("Budget planner",))
    st.caption(
        f"Maximum cost per 1,000 requests for this volume · USD {budget * 1000 / count:,.6g}"
    )
    if error:
        st.error("Release verification failed. Recommendations are unavailable.")
        return
    if release is None:
        st.info("Recommendations need approved benchmark results with matching prices.")
        st.write("You can compare token costs in Budget planner while waiting for results.")
    else:
        group, version, prefs = controls(release, budget, count)
        result = recommend(group, prefs, version)
        show_results(result, prefs)
        download(
            "recommendations", recommendation_report, release, group, version, prefs, result
        )
    with st.expander("How the recommendation works"):
        st.markdown(
            "- Interactive work uses the 95th percentile of latency. Batch work uses "
            "the median. These settings select the latency constraint only.\n"
            "- Compare the latest result per model version for the same task, prompt set, "
            "scorer and conditions. Every scheduled outcome must be confirmed and every "
            "successful request scored. Quality is conditional on success.\n"
            "- Monthly cost uses the selected benchmark price per 1,000 requests times "
            "monthly volume divided by 1,000. A zero budget requires verified zero cost.\n"
            "- Score combines quality and the unspent fraction of your budget. A free "
            "model retains the full fraction at zero budget. Ties favor higher quality, "
            "then lower cost, then provider, model and revision in alphabetical order.\n"
            "- Scores reflect your preferences. Historical measurements cannot guarantee "
            "future latency, quality, reliability or spend."
        )
