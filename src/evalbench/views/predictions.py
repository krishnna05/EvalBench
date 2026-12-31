"""Predict from numeric request characteristics without collecting prompt text."""

import streamlit as st

from evalbench.services import prediction
from evalbench.services.operations import checked
from evalbench.services.pricing import MAX_INPUT, load_catalog
from evalbench.services.reports import report
from evalbench.views.reports import download

LABELS = {
    "elapsed_ms": "Latency (ms)",
    "output_tokens": "Output tokens",
    "failure": "Failure risk",
}


def render(folder, release, error):
    st.header("Predict performance", anchor=False)
    st.write(
        "Estimate response time, output length and failure risk from task and prompt size."
    )
    bundle, failed = checked(
        "predictor", prediction.load_bundle, folder / "predictor.json", release
    )
    if error or failed:
        st.error("Model verification failed. Predictions are hidden.")
        if not error:
            st.button("Retry predictor")
        return
    if bundle is None:
        st.info("No predictor has been approved for this release.")
        st.caption(
            "You can still estimate spending with your own token counts in Budget planner."
        )
        return
    st.text(" · ".join(bundle["identity"]))
    st.caption(f"Training report SHA-256 · {bundle['report_sha256'][:12]}…")
    st.text(f"Release {release.version} · {bundle['conditions']} · {bundle['source']}")
    models = bundle["models"]
    task = st.selectbox(
        "Prediction task", sorted({t for m in models.values() for t in m["bounds"]})
    )
    ranges = []
    for key, model in models.items():
        if task in model["bounds"]:
            ranges.append(
                {
                    "Measure": LABELS[key],
                    **{
                        field: f"{lo}–{hi}"
                        for field, (lo, hi) in zip(
                            ("Characters", "UTF-8 bytes", "Words"),
                            model["bounds"][task],
                            strict=True,
                        )
                    },
                }
            )
    st.caption("Training ranges for this task")
    st.table(ranges, alt="Supported input ranges by prediction target")
    with st.form("request_shape"):
        left, center, right = st.columns(3)
        chars = left.number_input("Characters", 1, 2048, value=None)
        size = center.number_input("UTF-8 bytes", 1, 8192, value=None)
        words = right.number_input("Words", 1, 1024, value=None)
        inputs = st.number_input(
            "Billable input tokens for cost (optional)", 1, MAX_INPUT, value=None
        )
        submitted = st.form_submit_button("Estimate performance", type="primary")
    if not submitted:
        return
    try:
        results = prediction.predict(bundle, task, chars, size, words)
    except ValueError as exc:
        st.warning(str(exc))
        return
    if not results:
        st.warning("These counts fall outside all supported training ranges.")
        return
    for col, (name, label) in zip(st.columns(3), LABELS.items(), strict=True):
        if name not in results:
            col.metric(label, "—")
            col.caption("Unsupported for this request")
            continue
        value, interval = results[name]
        col.metric(label, f"{value:.1%}" if name == "failure" else f"{value:,.1f}")
        if interval:
            col.caption(f"90% prediction interval {interval[0]:,.1f}–{interval[1]:,.1f}")
        else:
            col.caption("No validated interval")
    cost = catalog = None
    if inputs is not None:
        catalog, failed = checked(
            "pricing", load_catalog, folder.parent / "configs/pricing.toml"
        )
        if failed:
            st.warning(
                "Prices unavailable. Retry by changing the input or refreshing the page."
            )
        cost = prediction.derived_cost(bundle, results, catalog, inputs)
        if cost is None:
            st.caption(
                "Cost requires predicted output tokens and an exact standard price match."
            )
        else:
            st.metric("Estimated USD per request", f"${cost:.6g}")
            st.caption(
                f"{catalog.version} · Standard uncached text, excluding tools and taxes."
            )
    download(
        "prediction",
        report,
        "prediction",
        dict(task=task, characters=chars, utf8_bytes=size, words=words, input_tokens=inputs),
        dict(
            estimates={
                k: dict(value=v, interval_90=interval) for k, (v, interval) in results.items()
            },
            usd_per_request=cost,
        ),
        release=release,
        sources=dict(
            identity=bundle["identity"],
            source=bundle["source"],
            conditions=bundle["conditions"],
            predictor_sha256=prediction.APPROVED_SHA256,
            training_report_sha256=bundle["report_sha256"],
            catalog=catalog.version if catalog else None,
        ),
        limits="Estimates apply only to the recorded conditions. "
        "They are not measurements or a billing guarantee.",
    )
    st.subheader("What influenced the model?", anchor=False)
    for key in results:
        with st.expander(LABELS[key]):
            explain(models[key], key)
    st.caption(
        "Importance measures the average change in held-out error after shuffling a "
        "feature. Correlated features can share importance. These global results do "
        "not explain a single request or establish cause. Estimates depend on the "
        "recorded conditions and can change with workload or hardware."
    )


def explain(model, key):
    loss = "Brier score" if key == "failure" else "mean absolute error"
    st.caption(
        f"Held-out {loss} on {model['prompts']} prompts was {model['loss']:.4g} "
        f"against a baseline of {model['baseline']:.4g}."
    )
    st.dataframe(
        [
            {"Feature": name, "Increase in error": delta}
            for name, delta in sorted(model["importance"].items(), key=lambda pair: -pair[1])
        ],
        hide_index=True,
        alt="Increase in held-out error after shuffling each feature",
    )
