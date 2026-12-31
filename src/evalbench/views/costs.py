"""Cost scenarios inside the existing budget planner."""

from decimal import Decimal

import streamlit as st

from evalbench.services.operations import age_label, checked
from evalbench.services.pricing import (
    MAX_INPUT,
    MAX_OUTPUT,
    PRICING_URL,
    Scenario,
    load_catalog,
    quality_pairs,
    savings,
)
from evalbench.services.reports import cost_report
from evalbench.views.reports import download


def money(value, symbol="$"):
    if value and abs(value) < Decimal("0.01"):
        return f"{symbol}{value:.5g}"
    return f"{symbol}{value:,.2f}"


def sources(catalog):
    with st.expander("Rates and assumptions"):
        st.caption(
            f"{catalog.version} · Reviewed {catalog.reviewed} · {age_label(catalog.reviewed)}"
        )
        st.write(
            "USD per million uncached input and billable output tokens, including "
            "reasoning tokens. These estimates assume standard text requests."
        )
        st.dataframe(
            [
                {
                    "Model version": r.sku,
                    "Input USD": float(r.input_rate),
                    "Output USD": float(r.output_rate),
                    "Effective": r.effective,
                    "Source": r.source,
                }
                for r in catalog.rates.values()
            ],
            column_config={"Source": st.column_config.LinkColumn(display_text="Source")},
            hide_index=True,
            alt="Input and output prices per million tokens by model version",
        )
        st.markdown(f"[OpenAI pricing]({PRICING_URL}) · Check current terms before budgeting.")
        st.caption(
            "Excludes cache discounts, batch and priority tiers, regional premiums, "
            "tools, retries and taxes. Each request is assumed to stay within "
            "272,000 input and 128,000 output tokens. Token use can vary by model."
        )


def quality(release, base, alternative):
    pairs = quality_pairs(release, base, alternative)
    st.markdown("**Quality trade-off**")
    if not pairs:
        st.caption(
            "No fully scored benchmark matches both model versions on the same workload. "
            "Cost estimates alone cannot establish quality."
        )
        return
    task = st.selectbox("Quality comparison task", list(pairs))
    a, b = pairs[task]
    st.write(
        f"{a.model} scored {a.quality:.1%} and {b.model} scored {b.quality:.1%}. "
        f"The alternative differs by {(b.quality - a.quality) * 100:+.2f} percentage points."
    )
    st.caption(
        f"{a.prompts:,} prompts · {a.source} · {a.conditions} · "
        f"Collected {a.collected} and {b.collected} · Release {release.version}"
    )
    st.caption(
        "These scores describe the benchmark workload. They do not predict "
        "quality for the token counts above."
    )
    return task


def render(path, release, budget, daily, days, active):
    st.subheader("Compare model costs", anchor=False)
    st.caption(
        "Use the same token counts and request volume for both models. "
        "Estimates use dated prices and make no API calls."
    )
    catalog, failed = checked("pricing", load_catalog, path)
    if failed:
        st.warning("Verified prices are unavailable. Your budget targets still apply.")
        st.button("Retry prices")
        return
    models = catalog.rates
    left, right = st.columns(2)
    base = models[left.selectbox("Baseline model", list(models))]
    other = models[
        right.selectbox("Alternative model", [sku for sku in models if sku != base.sku])
    ]
    a, b = st.columns(2)
    inputs = a.number_input(
        "Input tokens per request",
        1,
        MAX_INPUT,
        1000,
        help="Include instructions and conversation history.",
    )
    outputs = b.number_input(
        "Output tokens per request",
        0,
        MAX_OUTPUT,
        250,
        help="Include all billable reasoning tokens.",
    )
    scenario = Scenario(inputs, outputs, daily, days)
    first, second = scenario.estimate(base), scenario.estimate(other)
    change, fraction = savings(scenario, base, other)
    with st.container(border=True):
        left, right = st.columns(2)
        for col, rate, estimate in ((left, base, first), (right, other, second)):
            col.metric(f"{rate.model} / month", money(estimate.monthly))
            room = Decimal(budget) - estimate.monthly
            col.caption(f"{money(abs(room))} {'over budget' if room < 0 else 'remaining'}")
        if change:
            direction = "less" if change > 0 else "more"
            relative = f" ({abs(fraction):.1%})" if fraction is not None else ""
            st.text(
                f"{other.model} costs {money(abs(change))} {direction} per month"
                f"{relative}, or {money(abs(change) * 12)} {direction} over 12 months."
            )
        else:
            st.write("Both options have the same estimated cost.")
    fx = st.number_input(
        "INR per USD (optional)",
        min_value=0.0001,
        max_value=100000.0,
        value=None,
        format="%.4f",
        step=0.01,
        placeholder="Enter your exchange rate",
    )
    factor = Decimal(str(fx)) if fx is not None else None
    symbol = "₹" if factor else "$"
    st.caption(
        "Breakdown in USD"
        if not factor
        else f"Using ₹{factor} per USD. The budget totals above stay in USD."
    )
    amounts = first.amounts(factor)
    comparison = second.amounts(factor)
    st.table(
        [
            {
                "Period": period,
                base.sku: money(amount, symbol),
                other.sku: money(comparison[period], symbol),
            }
            for period, amount in amounts.items()
        ],
        alt="Estimated spending by period for the two selected models",
    )
    st.caption(
        f"{daily:,} requests per operating day × {days} days per month. "
        "Annual estimates assume 12 identical months."
    )
    task = quality(release, base, other)
    if active:
        download(
            "costs", cost_report, budget, scenario, catalog, base, other, factor, release, task
        )
    sources(catalog)
