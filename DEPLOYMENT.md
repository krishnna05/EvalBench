# EvalBench deployment

The preview runs as one Streamlit process. The public budget planner uses visitor inputs in memory. There are no model calls, credentials, persistent database or training tasks. A hosted URL has yet to be verified.

## Preflight

1. Follow [local setup](README.md#local-setup) and run the tests. In a separate clean Python 3.12 environment install only `requirements.txt`. It installs the dashboard and its dependencies. DuckDB and training tools stay in offline environments.
2. Run `python -m streamlit run streamlit_app.py` from the repository root. Check `/_stcore/health` for `ok`, then test both Home actions and all tabs. A $60 budget with 500 requests daily over 20 days should yield $6 per 1,000 requests on the planner and Home.
3. Review changes and GitHub Actions. Under repository settings, protect main with a required pull request and both Python matrix checks after they have run. Verify enforcement before relying on it. Connected main pushes can trigger updates immediately.

## Cost planner

Enable **Compare model costs** in Budget planner. The default scenario uses 1,000 uncached input tokens, 250 billable output tokens, 1,000 daily requests and 30 days. At the included rates, monthly estimates are $187.50 for GPT-5.4 and $56.25 for GPT-5.4 mini. Reverse the selection to check the direction of savings. An optional manual exchange rate of 80 INR per USD converts the first estimate to ₹15,000. This is a test input.

Keep `configs/pricing.toml` in the checkout. For updates, check [standard API pricing](https://developers.openai.com/api/docs/pricing) and the dated provider announcements linked in the file. Confirm the exact [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4), [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [GPT-5.5](https://developers.openai.com/api/docs/models/gpt-5.5) snapshot names, token limits and availability. Update the review date and catalog version together. Keep the rate effective date distinct from the model revision. Enter standard input and output prices as decimal strings in USD per million tokens. Recheck test expectations after price changes. Invalid or missing rates disable comparisons while leaving the basic planner available.

The planner performs local scenario arithmetic. It does not check account rates, exchange markets or provider availability. Use total billable output including reasoning tokens. The supported range is 1–272,000 input and 0–128,000 output tokens per request. Exclude sessions that cross the standard pricing threshold. Monthly and annual totals assume unchanged rates and volume. Savings compare identical token counts. Absolute differences still apply when the baseline is zero, but percentage savings are undefined.

Quality differences use the latest approved result for each exact provider, model and revision. Only fully scored rows with matching workloads qualify. Use provider `OpenAI`, the model name and the separate revision date from the catalog. Pricing alone never produces a quality score.

## Guided recommendations

Use **Find a model** in Budget planner or open Recommendations. The monthly budget and volume come from the planner. Check that editing the workload and returning preserves the selected constraints. Without an approved benchmark release, the page shows the cost ceiling and explains why no recommendation is available.

Interactive use applies a p95 latency ceiling. Batch use applies a median ceiling. The choice does not change the billing tier. Initial settings are 2,000 ms, 80% quality, 95% reliability and equal preference weights. These are adjustable examples. The service compares the latest result per model version within one task, workload and price version. It requires all outcomes to be confirmed and all successes to be scored. Quality measures correctness among successful requests. Reliability measures successes among confirmed requests. Costs use benchmark rates for the selected workload, independent of the token estimates in the planner.

Monthly USD equals USD per 1,000 multiplied by monthly requests and divided by 1,000. Apply every limit before ranking. At quality weight `w` from zero to one, score equals `w × quality + (1 − w) × unspent budget fraction`. A verified zero-cost option retains the full budget fraction at a zero budget. Missing costs never qualify. Ties favor higher quality, then lower cost, then alphabetical model identity.

Check that increasing the quality weight can change the top choice without changing eligibility. On the cost-quality frontier, equal points stay together. A model is dominated when a qualifying alternative improves quality or cost without worsening the other. If no model qualifies, inspect the individual reasons. The app never relaxes a limit automatically.

## Public benchmark overview

Before staging a public file, review the source outside Git. Record the versioned source ID in `APPROVED_SOURCES` in `src/evalbench/services/publication.py` only after confirming the rights for that version. The registry starts empty. An `Approval()` entry permits aggregate results only. The IDs `pilot-v1`, `fixture` and `synthetic` are always excluded. Offline collection and training permissions remain separate.

For historical records, set `history_license` to the exact reviewed license label. Grant individual `text_fields` only when redistribution is permitted. The file may request fewer fields. Predictor publication requires its own `predictor=True` approval. Each artifact still requires its own digest. The loaders reject unexpected fields and duplicate JSON keys.

Run `python checks/audit.py` from a full checkout before pushing. Review every allowed value for sensitive content and verify source provenance manually. Validation in CI happens after upload and cannot prevent disclosure through Git history.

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

## Predictions

The Predictions tab loads a fixed `dashboard/predictor.json` only when an approved overview and a reviewed digest in `evalbench.services.prediction.APPROVED_SHA256` exist. The default is disabled. No visitor model uploads, executable serialization, training packages or remote requests are needed. Missing or corrupt approved files hide estimates. Check that other tabs remain usable.

Start with a separately approved private [training export](TRAINING.md). Verify the report digest and exact provider, model, revision, source, task and conditions against the approved overview. Review the effects of any change in settings or hardware. The restricted `predictor-v1` bundle supports one configuration, at most three targets, 32 trees per target, depth four and two million bytes total. Approve the final bytes, including public scope, release version and publication flag, together with their pin. Do not add synthetic models, raw observations or private metadata.

Require independent calibration review before marking failure risk as `calibration_reviewed`. Regression intervals are optional per task. Supply a positive absolute residual radius in target units only after separate calibration and independent evaluation. Record `independent`, `coverage`, `prompts` and `radius` under the target's `intervals` entry for that task. The display threshold is at least 90% empirical coverage on at least 50 independent prompts. This threshold alone cannot guarantee future coverage. Omit intervals without evidence.

Check the training ranges with character, UTF-8 byte and whitespace-delimited word counts. The app accepts no prompt text. Cost uses a separate user-supplied billable input count and expected output tokens only when the standard price catalog matches the exact model identity. Local model estimates never inherit hosted prices.

## Community Cloud

After deployment approval, follow the [official deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

1. Sign into Community Cloud with GitHub and choose **Create app**. Select the existing repository option.
2. Choose [krishnna05/EvalBench](https://github.com/krishnna05/EvalBench), branch `main`, file `streamlit_app.py`. Select Python 3.12 in Advanced settings. Leave secrets empty.
3. Confirm public visibility and subdomain before deploying. Prefer `evalbench` if available. Confirm any alternative with the owner.
4. Check logs for successful installation. Test signed out on desktop and mobile, including an input change, benchmark availability notice, methodology and repository link. Retest after sleep before publishing a verified URL.

## Operations

See the [maintenance guide](MAINTENANCE.md) for logs, offline operation, Docker, release updates and recovery.

[Streamlit documents](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app) sleep after 12 hours of inactivity and approximate, changeable limits of 690 MB–2.7 GB memory and 0.078–2 CPU cores. Expect wake delays. Avoid keep-alives and paid services.

For import failures check the branch, Python version, root requirements file and package installation. For startup errors inspect sanitized build logs and use the workspace reboot command. Revert a failing update through a reviewed Git revert, then repeat the signed-out checks. No benchmark or model artifacts are required for this preview.
