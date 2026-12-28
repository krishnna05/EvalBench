"""Explore a reviewed historical selection without sending model requests."""

from collections import Counter

import streamlit as st

from evalbench.services.history import (
    MEASURES,
    TEXT_FIELDS,
    correlation,
    distribution,
    load_history,
)


def dictionary():
    with st.expander("Data dictionary"):
        st.markdown(
            "- **Record** identifies one scheduled request. A prompt can appear in several "
            "repetitions. Category groups related prompts within a task.\n"
            "- **Status** records success, failure, pending work or an unknown outcome.\n"
            "- **Score** is 1 for a correct answer and 0 for an incorrect answer.\n"
            "- **Latency** measures the final successful attempt in milliseconds.\n"
            "- **Input and output tokens** are counts reported by the model provider.\n"
            "- **Cost** estimates USD for this request at the recorded price version.\n"
            "- **Missing** means unavailable. Zeros are measured values.\n"
            "- **Prompt, reference and response** show only excerpts cleared for publication."
        )


def profile(rows):
    left, right = st.columns(2)
    label = left.selectbox("Distribution", list(MEASURES))
    other = right.selectbox("Compare with", [name for name in MEASURES if name != label])
    field = MEASURES[label]
    bins, outliers = distribution(rows, field)
    if bins:
        st.bar_chart(
            {"Range": [item[0] for item in bins], "Requests": [item[1] for item in bins]},
            x="Range",
            y="Requests",
            color="#1D4ED8",
            height=245,
        )
    else:
        st.info("No measurements for this field in the selection.")
    n, r = correlation(rows, field, MEASURES[other])
    if r is None:
        st.caption(
            f"{n} complete pairs. Correlation needs at least three pairs and "
            "variation in both fields."
        )
    else:
        st.caption(
            f"Pearson r = {r:.3f} across {n} complete request pairs. "
            "Repeated prompts can influence this descriptive measure."
        )
    with st.expander("Missing values"):
        st.dataframe(
            [
                {"Field": name, "Present": len(rows) - missing, "Missing": missing}
                for name, key in MEASURES.items()
                for missing in [sum(getattr(row, key) is None for row in rows)]
            ],
            hide_index=True,
        )
    if outliers is None:
        st.caption("Outlier checks require four measurements and a nonbinary field.")
    else:
        st.caption(
            f"{len(outliers)} potential outliers beyond 1.5 times the interquartile "
            "range below Q1 or above Q3."
        )
        if outliers and st.checkbox("Inspect outliers only"):
            return [row for row in rows if row.id in outliers]
    return rows


def playground(rows, history, result):
    st.subheader("Historical playground", anchor=False)
    st.caption("Inspect a saved request. No prompt is sent and no new cost is incurred.")
    rows = sorted(rows, key=lambda r: (r.prompt_id, r.repetition, r.id))
    size = 25
    pages = (len(rows) + size - 1) // size
    page = st.selectbox("Page", range(1, pages + 1)) if pages > 1 else 1
    visible = rows[(page - 1) * size : page * size]
    st.dataframe(
        [
            {
                "Record": r.id,
                "Prompt ID": r.prompt_id,
                "Repeat": r.repetition,
                "Category": r.category,
                "Status": r.status,
                **{name: getattr(r, key) for name, key in MEASURES.items()},
            }
            for r in visible
        ],
        hide_index=True,
    )
    by_id = {row.id: row for row in visible}
    row = by_id[st.selectbox("Record", list(by_id))]
    st.text(f"{row.prompt_id} · Repeat {row.repetition} · {row.status}")
    with st.container(border=True):
        for label in TEXT_FIELDS:
            st.markdown(f"**{label.title()}**")
            value = history.texts.get(row.id, {}).get(label)
            if value is None:
                st.caption("No public text available.")
            else:
                st.text(value)
        st.divider()
        for name, key in MEASURES.items():
            value = getattr(row, key)
            st.text(f"{name}   {value if value is not None else '—'}")
        st.text(f"Scorer {result.scorer} · Price version {result.price_version or '—'}")


def explorer(folder, release, error):
    st.header("Data explorer", anchor=False)
    try:
        history = load_history(folder, release)
    except ValueError:
        error = True
    if error:
        st.error("Release verification failed. Historical records are hidden.")
        return
    if history is None:
        st.info("No historical records have been approved for public viewing yet.")
        st.write(
            "The historical playground will let you inspect saved examples and compare "
            "scores, token usage, latency and cost without running a model."
        )
        dictionary()
        return
    indices = sorted({r.summary for r in history.records})
    tasks = sorted({release.rows[i].task for i in indices})
    task = st.selectbox("Explore task", tasks)
    options = {}
    for i in indices:
        summary = release.rows[i]
        if summary.task == task:
            options[f"{i + 1} · {' · '.join(summary.identity)} · {summary.collected}"] = i
    index = options[st.selectbox("Model and collection date", list(options))]
    result = release.rows[index]
    st.text(f"Release {release.version} · {result.source} · {result.conditions}")
    st.text(f"License · {history.licenses[result.source]}")
    rows = [r for r in history.records if r.summary == index]
    counts = Counter(r.category for r in rows)
    categories = st.multiselect("Categories", sorted(counts), placeholder="All categories")
    if categories:
        rows = [r for r in rows if r.category in categories]
    st.caption(
        f"{len(rows):,} public records selected out of {result.scheduled:,} "
        "scheduled requests. This selection may differ from the full run."
    )
    with st.expander("Category counts"):
        st.dataframe(
            [{"Category": k, "Records": v} for k, v in counts.most_common()], hide_index=True
        )
    selected = profile(rows)
    playground(selected, history, result)
    dictionary()
