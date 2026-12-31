# EvalBench methodology

**methods-v1** · Use this guide to interpret and reproduce an EvalBench report. A budget is a planning input, a benchmark describes a recorded workload, and a prediction is a model estimate. None guarantees future results.

## Evidence and collection conditions

Each benchmark summary identifies the provider, model revision, source, task, collection date, scorer, conditions and workload digest. Check these fields before comparing numbers. Hardware, inference settings, warm-up state and retries can affect latency. A local measurement cannot establish hosted API performance or historical spend.

The offline runner sends one prompt at a time to a configured local server. It tracks individual attempts separately from logical requests. A model, prompt and repetition identify a scheduled request. A retry can add a timeout without creating another scored example. A reservation interrupted before confirmation leaves issuance uncertain. Pending and unknown outcomes are not successes.

The public app reads reviewed releases. The synthetic pilot, development fixtures and raw run databases are excluded. Summary approval does not grant permission to display prompt or response text. Artifact digests check file identity. They cannot establish sampling quality or publication rights.

## Scores, reliability and latency

- **Quality** = correct answers ÷ scored requests. The binary scorer gives a correct answer 1 and an incorrect answer 0. Missing scores are excluded.
- **Coverage** = scored requests ÷ scheduled requests. A high quality score with low coverage can hide failures.
- **Reliability** = successful requests ÷ confirmed logical requests. Count a confirmed request once even after retries. A reservation alone is insufficient.
- **Median and p95** are the 50th and 95th percentiles of final successful attempt times in milliseconds. They exclude earlier retries, backoff and failed requests. Check reliability alongside speed.

An undefined ratio stays missing. A dash, blank numeric CSV field or JSON null means unavailable. Zero is a measured or calculated value. Repetitions count separately in summaries. For example, 8 correct answers among 10 scored requests give 80% quality. With 12 scheduled requests, coverage is 83.3%. This example is illustrative.

## Rankings and recommendations

Use the latest result per model revision and task. Compare only matching sources, task, scorer, conditions, workload digest, prompt count and schedule size. A quality trend compares the latest two dates for the same version with matching workloads and full scoring. A percentage point is a difference between percentages.

Rank higher quality and reliability first and lower latency and cost first. Ties use unrounded values and share a rank. Quality ranking requires all scheduled requests to be scored. Reliability ranking requires confirmed issuance for all. Do not rank costs across price versions. A supplied quality interval describes uncertainty for one result. Rank order alone cannot establish significance.

Recommendations require complete issuance, scores for all successes, a compatible price and the selected latency measurement. Interactive uses p95 and batch uses the median. First apply the limits. Then combine quality and the unspent fraction of the monthly budget using the selected weights. A verified free option keeps the full fraction at zero budget. Break ties by quality, cost and model identity. A model is dominated if a qualifying alternative improves quality or cost without worsening the other. A preference score is not a probability.

## Spending estimates

Monthly requests = daily requests × operating days. Divide the monthly budget by this count for the per-request ceiling. Multiply by 1,000 for the batch comparison unit.

For a fixed token scenario, USD per request = (input tokens × input rate + output tokens × output rate) ÷ 1,000,000. Include billable reasoning tokens. Multiply by monthly requests, then by 12 for annual estimates. Savings equal baseline spend minus alternative spend. Divide by baseline spend for the savings fraction unless the baseline is zero. INR values use the visitor's manual INR per USD rate.

Catalog prices are dated standard text rates. Both models use identical token counts. Real usage can differ. Exclude discounts, cached inputs, batch and priority rates, taxes, retries, tools and regional premiums. Benchmark spending estimates instead use the release's USD per 1,000 requests and its price version.

## Historical selections and paired tests

Explorer uses the selected public records, which may cover only part of a run. Histograms omit missing values. Pearson correlation requires at least three complete pairs with variation in both measures. Repeated prompts can affect the result. Correlation does not establish cause. Outliers fall beyond 1.5 interquartile ranges from the inclusive quartiles. The outlier filter changes only the historical table.

The lab matches prompt IDs, categories and repetitions within a workload. Average second-minus-first differences within each prompt, then weight prompts equally. Exclude a prompt for a measure when a required repetition is missing. Reliability uses confirmed outcomes. Quality, cost and latency require successful requests. Costs must share a price version.

Inference requires complete coverage, variation, reviewed independence and at least 20 prompts. The 95% percentile interval uses 2,000 paired bootstrap draws with seed 1701. The two-sided permutation test requires reviewed exchangeability. It enumerates label swaps through 14 nonzero differences, otherwise uses 9,999 random draws with seed 1702 and a plus-one correction. Holm adjustment covers four measures for one pair and task at 0.05. It does not cover additional comparisons. Insufficient evidence does not establish equivalence.

## Predictions and limitations

Prediction inputs are task, character count, UTF-8 byte count and word count. Training separates prompt families before tuning. Held-out mean absolute error is compared with the training median baseline. Failure probabilities use Brier score against training prevalence. Permutation importance measures the change in held-out error after shuffling a feature. It describes a model globally.

An approved predictor applies only to the stated model version, conditions and supported input ranges. Optional 90% prediction intervals require independent evidence and do not guarantee future coverage. Estimated request cost requires a matching price and a separate billable input count. Scores, latencies and prices can change with the workload.

## Replay a report

1. Save the report, this guide and the matching repository revision. Check app and method versions, release ID and any overview, history or predictor SHA-256 against the reviewed files. Stop if they differ. Never substitute private data.
2. In a clean Python 3.12 or 3.13 environment run `python -m pip install -r requirements.txt` and `python -m streamlit run streamlit_app.py` from that checkout.
3. Open the corresponding view. Restore budget and volume first. Reapply the filters, including model revisions, workload, price version, providers, task, preferences and collection dates as applicable. An empty provider filter means all providers. History summary indices start at zero. Explorer pages start at one.
4. Download again and compare raw results before display rounding. The leaderboard CSV follows Rank by, independent of visual column sorting. JSON monetary decimals may be strings to preserve precision. Quality and reliability use fractions. Paired JSON effects use fractions, milliseconds and USD per request. The app converts fractions to percentage points and costs to USD per 1,000.
5. To reproduce the offline pipeline checks without provider calls, install `requirements-dev.txt` and `requirements-training.txt` together and run `python -m pytest -q`. These tests use synthetic examples. They cannot reproduce unavailable real-world observations.

Reports may include budget inputs, numeric prompt characteristics or public record identifiers. Review them before sharing. They exclude prompt, reference and response bodies and model trees.
