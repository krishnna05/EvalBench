# EvalBench prompt pilot v1

For the larger four-task workload, see [benchmark v2](BENCHMARK.md).

This is a small, public set of original synthetic prompts and reference answers for testing the offline pipeline. It contains no model responses, measured results or visitor data. The examples are public, so even the test split cannot establish unseen model performance. Do not use this pilot to rank models, train predictors or estimate real-world quality.

## Reproduce the input table

From the repository root in a clean Python 3.12 environment run

```sh
python -m pip install -r requirements-data.txt
python -m evalbench.pipelines.prompts
python -m evalbench.pipelines.prompts --prepare
```

The first command after installation checks the source without writing a dataset. The second creates an ignored local file at `data/processed/pilot-v1.parquet`. Pass `--root` with the checkout path when running elsewhere. Both commands work offline after installation.

## Preview a private run

After installing the checkout, run this from the repository root.

```sh
python -m evalbench.pipelines.runner --run-id demo --model example --revision demo --hardware CPU --conditions warm
```

This validates 18 inputs without contacting a server or writing results. The preview does not inspect existing runs. Only add `--execute` after separate collection approval. Replace the placeholders with the installed model, exact revision, hardware and inference conditions. These are operator declarations. Verify the server is offline, uses local weights and cannot forward requests to hosted models. The runner only connects to loopback, but cannot enforce the server's outbound policy.

Use one run ID per model and configuration. The default adapter uses Ollama on port 11434. Select `--provider local-chat` for a local chat completions server on port 8080. Both send one prompt at a time at temperature zero without reference answers. Template differences can affect comparisons.

| Option | Default | Range and meaning |
|---|---|---|
| --repeats | 1 | 1–10 passes through the source |
| --quota | 36 | 1–1000 attempts including retries across restarts |
| --retries | 1 | 0–3 retries per prompt and repetition with exponential backoff |
| --timeout | 30 | 1–300 seconds per socket operation |
| --tokens | 64 | 1–512 requested output tokens per attempt |

Resume by repeating the same command. The ignored SQLite file at `data/raw/runs/<run-id>.sqlite3` stores the manifest, scheduled observations, individual attempts and private responses keyed by observation ID. Changed settings or prompt content require a new ID. Completed observations remain final. Interrupted reservations consume quota and become unknown on resume. Timeouts may leave work running on the server. A retry can therefore duplicate inference. Exhausting quota leaves pending work incomplete. The command exits with status 1 for pending, unknown or failed observations.

Observation latency covers the final attempt only. Inspect attempts for retry timings. Missing token counts and uncomputed scores stay null. Do not publish the database or treat pilot responses as performance evidence.

## Score and verify a local snapshot

Use the pinned data dependencies above. These commands create and independently rebuild a deterministic synthetic example without contacting a model or opening any saved runs.

```sh
python -m evalbench.pipelines.snapshot --fixture --version fixture-v1
python -m evalbench.pipelines.snapshot --fixture --version fixture-v1 --verify
```

For previously authorized local runs, substitute one or more saved run IDs and a new version.

```sh
python -m evalbench.pipelines.snapshot --run first --run second --version trial-v1
python -m evalbench.pipelines.snapshot --run first --run second --version trial-v1 --verify
```

Each version occupies a new ignored directory under `data/processed/snapshots/`. Staging reads SQLite in read-only mode and validates the source, schedule, response joins, token counts, timings and retry history. Resume interrupted runs with unresolved reservations before staging. Verification rebuilds from the same inputs and compares every file byte for byte. Changed runs or writer versions may require a new version. Keep the original runs for verification.

The scorer `pilot-exact-v1` strips outer whitespace. Arithmetic requires a single ASCII integer and accepts an optional sign and leading zeros. Extraction preserves case and punctuation. Classification compares the entire label ignoring case. Extra explanations score zero.

| File | Contents |
|---|---|
| observations.parquet | One row per run ID and observation ID, with task, family, split, repetition, status, error, final latency, usage and binary score. Failed, pending and unknown rows have null scores. |
| attempts.parquet | One row per attempt, joined on run ID and observation ID. Includes attempt number, UTC start, outcome and elapsed milliseconds. |
| manifest.json | Scope, version, source register, run settings, status and split counts, scoring and writer versions, Parquet sizes, row counts and SHA-256 digests. |

The fixture uses artificial timestamps, answers and timings. Neither mode exports prompt, reference or response bodies. Operator-supplied settings can still contain sensitive information. Collection commit and pricing are unknown in the current run format. Checksums establish consistency only. Both modes prohibit publication.

## Query a local snapshot

Install with `python -m pip install -c constraints.txt ".[analytics]"` and stage the fixture above. Use only trusted local snapshots that remain unchanged while open. The service verifies file sizes, checksums, scope and row counts against the manifest. A matching manifest cannot establish publication rights or authenticity.

```python
from pathlib import Path
from evalbench.services.analytics import open_snapshot

with open_snapshot(Path("data/processed/snapshots/fixture-v1")) as report:
    selection = {"task": "extraction", "split": "test"}
    summaries = report.summary(selection)
    rows = report.page(selection, sort="elapsed_ms", limit=20, offset=0)
    csv_text = report.export_csv(selection, summary=True)
```

Filters combine exact matches on run ID, provider, model, revision, source, task, split, family ID, prompt ID, status and error. Each summary covers one run. Filtering by outcome changes the denominator. Leave status and error unrestricted when measuring reliability.

- Quality averages non-null scores across logical requests. Coverage divides scored rows by scheduled rows. Repetitions count individually.
- Reliability divides successful requests by logical requests with at least one confirmed attempt. An interrupted reservation alone does not confirm issuance. Attempt counts include reservations. Timeout counts include retries.
- Median and p95 use final successful attempt times in milliseconds. Undefined ratios and missing latencies remain null. No price or statistical significance is inferred.

The synthetic example has 10 correct answers among 15 scored requests, 16 confirmed requests and 18 scheduled rows. Its artificial timings and scores describe only the fixture.

Each session uses one DuckDB thread with a 128 MB database memory limit and no disk spill. Inputs are capped at 100 runs, 25 MiB combined Parquet size and one million rows per table. Pages contain at most 100 rows. CSV reports include snapshot identity, scope and filters. Exports reject empty selections or more than 1,000 rows or two million characters. Omit `summary=True` for observation details. Keep all exports local.

## Contract

The input is a UTF-8 CSV with LF endings and a fixed header. The Parquet output prepends the registered source ID. All columns are non-null strings. The schema metadata records `prompts-v1` and offline scope.

| Field | Meaning |
|---|---|
| source_id | Versioned key in [the register](../../configs/sources.toml) |
| prompt_id | Stable unique identifier within the source |
| family_id | Related prompt template, confined to one task and split |
| split | train, validation or test |
| task | arithmetic, extraction or classification |
| prompt | Unique after normalization, up to 2,048 printable characters |
| reference | Expected short answer, up to 256 printable characters |

Each of the nine task and split combinations contains two examples. Templates stay together to reduce leakage. Arithmetic references are integers, extraction references occur verbatim in the prompt and classification labels are specified by each prompt. Structural validation cannot establish answer correctness. Review answers before registering new content.

## Source and publication policy

Only commit samples cleared for public source control. Keep unreviewed inputs under ignored `data/raw/`. Before adding a source, review its origin, license, personal information, redistribution terms and each reference answer. Use a new version ID for changed bytes, record the review date and count, and calculate SHA-256 over the exact CSV bytes. Review the register and CSV together. The digest detects changes to approved inputs but cannot independently verify rights or privacy.

The pilot permits offline use only and is excluded from training. The public sample file is separate from the website release process. Never promote it to the live dashboard or publish responses based on this approval. Future releases require separate checks for prompt display, generated text, model terms, measured results and provenance.
