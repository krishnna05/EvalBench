# EvalBench deployment

The preview runs as one Streamlit process. The public budget planner uses visitor inputs in memory. There are no model calls, credentials, persistent database or training tasks. A hosted URL has yet to be verified.

## Preflight

1. Follow [local setup](README.md#local-setup) and run the tests. In a separate clean Python 3.12 environment install only `requirements.txt`. It installs the local `evalbench` package, Streamlit, DuckDB and PyArrow. The preview does not load local snapshots.
2. Run `python -m streamlit run streamlit_app.py` from the repository root. Check `/_stcore/health` for `ok`, then test both Home actions and all tabs. A $60 budget with 500 requests daily over 20 days should yield $6 per 1,000 requests on the planner and Home.
3. Review changes and GitHub Actions. Under repository settings, protect main with a required pull request and both Python matrix checks after they have run. Verify enforcement before relying on it. Connected main pushes can trigger updates immediately.

## Public benchmark overview

The preview ships without a release. Home and Benchmarks continue to show the visitor's budget target. The app never searches private run or snapshot folders. Missing or invalid approved data hides results and leaves the planner usable.

Publication requires separate approval. Review the aggregate-only `dashboard/overview.json` and pin its exact SHA-256 in `evalbench.services.overview.APPROVED_SHA256` in the same change. Review provenance, redistribution rights, pricing and calculations before pinning. Never relabel pilot or fixture data as public.

The `overview-v1` document has public scope, a version, an ISO publication date in `published`, `publish_results` true, `publish_text` false and up to 1,000 rows following the service's `Result` fields. Keep it within one million bytes. Supply one summary per provider, model, revision, task and collection day. Counts use binary scoring and distinct prompt IDs. Missing latency and cost are null. Estimated USD per 1,000 requests requires a price version.

The workload digest must cover the ordered prompt IDs, input versions, splits and repetitions. Include hardware and inference settings in the conditions. Quality changes compare the latest two collection dates only when workload, source, scorer, conditions, counts and full coverage match. A change in percentage points is descriptive and carries no significance claim.

## Leaderboard checks

Open Leaderboard and check that an absent or rejected release exposes neither rankings nor downloads. For approved releases, verify that task, workload and provider filters select the intended model versions. Compare the downloaded CSV against the filtered table. Sorting a displayed column changes the view only. The Rank by control determines ranks and export order.

Each row may include `p95_ms` for successful requests and a pair of decimal quality bounds, `quality_low` and `quality_high`. Omit unsupported fields. Only supply reviewed 95% bootstrap intervals computed offline over independent prompts after aggregating repetitions. Check sample sufficiency, full coverage, nondegenerate estimates and consistent scoring before approval. The dashboard cannot reconstruct uncertainty from aggregate counts.

Ranks use unrounded measurements and ties share a position. The next position skips the number of tied entries. Missing measurements remain blank in the CSV. Quality requires all scheduled requests to be scored and reliability requires confirmed issuance for every request. Different price versions disable cost ranking across the selection. Median and p95 describe successful attempts, so check reliability alongside latency.

## Explorer and historical playground

Explorer loads on demand. It never opens a run database or a private snapshot. With no public history it shows the data dictionary. A rejected file hides the explorer data without disabling the budget planner.

Historical publication needs its own review. Check each record for personal data, confidential material, source rights and output redistribution rights before committing anything. The pilot is excluded. A digest verifies file identity only. Review `dashboard/history.json` together with the pin in `evalbench.services.history.APPROVED_SHA256`. Never put private text into this file, even in unused fields.

- Use schema `history-v1`, scope `public`, the overview version and its exact digest in `overview_sha256`. Set `publish_results` to true and specify a boolean `publish_text`. The file limit is 4,000,000 bytes.
- In `sources`, key each license declaration by the corresponding overview source. Include `license`, `publish_results` and an explicit `text_fields` list of permitted fields. Use an empty list for numeric results only.
- Supply 1–5,000 `records` following the service's `Record` fields. Each `summary` is a zero-based index into the pinned overview rows. Keep record IDs unique and include each prompt and repetition only once per summary. Use null for missing measurements. Cost estimates require a price version.
- Keep `texts` separate, keyed by record ID. Include only individually reviewed `prompt`, `reference` or `response` fields up to 16,384 UTF-8 bytes each. Use an empty object when text publication is disabled. Check that text displays literally and does not appear in tables.

Charts and missing counts describe the selected public records only. Pearson correlation uses complete pairs within one task and collection, with at least three pairs and variation in both fields. Outliers use inclusive quartiles and 1.5 IQR fences for non-score fields with at least four values. The outlier checkbox narrows the historical table only. Confirm that changing category or page updates the 25-row view and selected record without making model requests.

## Statistical lab

The lab and the leaderboard's Paired statistics panel use the same approved history. No additional file is needed. With no review, matched records support descriptive differences only. The lab can select historical results. The leaderboard uses the selected latest results.

An optional `comparisons` list in the pinned history records reviewer decisions for up to 1,000 pairs. Each entry contains two distinct overview row indices in `summaries`, `independent_prompts` set to true and an `exchangeable` list drawn from `quality`, `reliability`, `latency` and `cost`. Omit the pair if dependence between prompts or sampling bias undermines bootstrap inference. Only list a measure if swapping model labels within prompt under the null is defensible. Review order effects, repeated templates, hardware, provider outages, timing and price changes. Never assume exchangeability solely from matching IDs.

The effect is the second model's value minus the first, averaged over repetitions within prompt and then equally across prompts. Quality and reliability use percentage points. Latency uses mean milliseconds. Cost uses estimated USD per 1,000 requests at a common price version. Each metric requires matching task, source, scorer, workload digest, conditions, prompt IDs, categories and repetition numbers. Missing values exclude the prompt for that metric. Partial coverage supports description only.

For each metric the initial screening threshold is 20 independent prompts with full coverage and varying paired differences. This threshold does not guarantee power. The 95% percentile interval uses 2,000 paired bootstrap draws with seed 1701. Collapsed intervals are suppressed. Tests use absolute paired mean differences, enumerating sign flips for up to 14 nonzero differences. Larger supports use 9,999 draws with seed 1702 and a plus-one correction. Resampling runs in batches of 64. Holm adjustment at 0.05 covers the four measures for a single model pair and task, counting withheld tests conservatively. Intervals are marginal. Exploring additional pairs or tasks is outside this correction.

## Community Cloud

After deployment approval, follow the [official deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

1. Sign into Community Cloud with GitHub and choose **Create app**. Select the existing repository option.
2. Choose [krishnna05/EvalBench](https://github.com/krishnna05/EvalBench), branch `main`, file `streamlit_app.py`. Select Python 3.12 in Advanced settings. Leave secrets empty.
3. Confirm public visibility and subdomain before deploying. Prefer `evalbench` if available. Confirm any alternative with the owner.
4. Check logs for successful installation. Test signed out on desktop and mobile, including an input change, benchmark availability notice, methodology and repository link. Retest after sleep before publishing a verified URL.

## Operations

[Streamlit documents](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app) sleep after 12 hours of inactivity and approximate, changeable limits of 690 MB–2.7 GB memory and 0.078–2 CPU cores. Expect wake delays. Avoid keep-alives and paid services.

For import failures check the branch, Python version, root requirements file and package installation. For startup errors inspect sanitized build logs and use the workspace reboot command. Revert a failing update through a reviewed Git revert, then repeat the signed-out checks. No benchmark or model artifacts are required for this preview.
