"""Shared statistical views for the lab and the leaderboard."""

from dataclasses import asdict

import streamlit as st

from evalbench.services import history as history_service
from evalbench.services.history import load_history
from evalbench.services.operations import checked
from evalbench.services.reports import report, summary
from evalbench.services.statistics import MIN_PROMPTS, compare
from evalbench.views.reports import download

LABELS = {
    "quality": ("Quality", 100, "pp"),
    "reliability": ("Reliability", 100, "pp"),
    "latency": ("Mean latency", 1, "ms"),
    "cost": ("Cost per 1,000", 1000, "USD"),
}


def number(value, scale):
    if value is None:
        return "—"
    return f"{value * scale:+.4g}" if value else "0"


def show_pair(release, history, a, b):
    left, right = release.rows[a], release.rows[b]
    try:
        effects = compare(release, history, a, b)
    except ValueError as exc:
        st.info(str(exc))
        return
    st.text(f"{left.task} · {left.prompts:,} scheduled prompts · {left.conditions}")
    st.text(f"First   {' · '.join(left.identity)} · {left.collected}")
    st.text(f"Second   {' · '.join(right.identity)} · {right.collected}")
    st.caption(
        "Differences are second minus first. Positive values favor the second model "
        "for quality and reliability. Lower latency and cost are better."
    )
    rows = []
    for effect in effects:
        label, scale, unit = LABELS[effect.name]
        interval = "—"
        if effect.interval:
            interval = " to ".join(number(v, scale) for v in effect.interval)
        rows.append(
            {
                "Measure": f"{label} ({unit})",
                "Pairs": effect.prompts,
                "Difference": number(effect.difference, scale),
                "95% interval": interval,
                "Raw p": effect.p,
                "Holm p": effect.adjusted,
            }
        )
    st.dataframe(rows, hide_index=True, alt="Paired differences and uncertainty by measure")
    download(
        "paired",
        report,
        "paired",
        dict(task=left.task, first=a, second=b),
        dict(first=summary(left), second=summary(right), effects=[asdict(e) for e in effects]),
        release=release,
        sources=dict(history_sha256=history_service.APPROVED_SHA256),
        limits="Second minus first. Raw effects use fractions, ms and USD per request. "
        "Intervals are marginal. Holm covers this pair and task only.",
    )
    for effect in effects:
        label = LABELS[effect.name][0]
        if effect.note:
            st.caption(f"{label} · {effect.note}.")
        elif effect.adjusted <= 0.05:
            st.write(f"**{label}** shows evidence of a difference after adjustment.")
        else:
            st.write(
                f"**{label}** has insufficient evidence of a difference after adjustment. "
                "This does not establish equivalence."
            )
    st.caption(
        "Pairs count distinct prompts. pp means percentage points. Intervals are "
        "per measure. Holm correction covers four tests for this pair and task only."
    )


def assumptions():
    with st.expander("How to interpret a paired comparison"):
        st.markdown(
            "1. Match prompt IDs, categories and repetition numbers within one workload. "
            "Average each prompt’s differences before giving every prompt equal weight.\n"
            "2. Report descriptive effects for complete pairs. Quality uses binary scores. "
            "Reliability uses confirmed outcomes. Latency and estimated costs use successful "
            "requests with measurements on both sides.\n"
            f"3. Require complete coverage, at least {MIN_PROMPTS} independent prompts and "
            "variation in paired differences for a 95% interval. Resample whole prompt pairs "
            "2,000 times and take the 2.5th and 97.5th percentiles.\n"
            "4. Test only where reviewers confirmed that model labels can be swapped under "
            "the null hypothesis. Use two-sided paired permutations and compare Holm-adjusted "
            "p-values with 0.05. A small p-value does not establish practical importance."
        )


def render(folder, release, error, models=None):
    if models is None:
        st.header("Statistical lab", anchor=False)
        st.write("Estimate how much two models differ on the same prompts.")
    history, failed = checked("history", load_history, folder, release)
    if error or failed:
        st.error("Release verification failed. Statistical results are hidden.")
        if not error:
            st.button("Retry history")
        return
    if history is None:
        st.info("Paired comparisons need approved records for two models on the same task.")
    elif models is not None:
        a, b = (release.rows.index(r) for r in models)
        show_pair(release, history, a, b)
    else:
        indices = sorted({row.summary for row in history.records})
        groups = {}
        for i in indices:
            groups.setdefault(release.rows[i].workload, []).append(i)
        options = {}
        for group in groups.values():
            for i in group:
                row = release.rows[i]
                if any(release.rows[j].identity != row.identity for j in group):
                    options[i] = f"{i + 1} · {' · '.join(row.identity)} · {row.collected}"
        if not options:
            st.info("No two model versions share a reviewed workload.")
        else:
            task = st.selectbox(
                "Comparison task", sorted({release.rows[i].task for i in options})
            )
            first = {label: i for i, label in options.items() if release.rows[i].task == task}
            a = first[st.selectbox("Baseline", list(first))]
            row = release.rows[a]
            second = {
                options[i]: i
                for i in groups[row.workload]
                if release.rows[i].identity != row.identity
            }
            b = second[st.selectbox("Comparison model", list(second))]
            st.caption(f"{release.version} · {row.source} · {row.scorer}")
            show_pair(release, history, a, b)
    assumptions()
