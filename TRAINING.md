# Offline experiments

Use a dedicated Python 3.12 or 3.13 environment from the checkout root. Training is optional and never runs inside Streamlit. The reviewed pilot is excluded. No predictor ships with the app.

## Reproduce the synthetic check

```sh
python -m pip install -r requirements-training.txt
python -m evalbench.pipelines.train --fixture --name smoke
python -m evalbench.pipelines.train --fixture --name smoke --verify
```

The fixture generates 420 distinct artificial prompts and outcomes. It exercises the code path only. It cannot estimate model performance. Reports stay under ignored `mlruns/`. Use a fresh name for a changed experiment. Verification retrains and compares the entire saved JSON byte for byte. Use the same platform, package versions, seed, inputs and code. The default model seed is 42. The generator uses an independent fixed seed of 731.

## Private observations

[Benchmark v2](data/sample/BENCHMARK.md) permits private training on measured observations. Its fourth task adds a structured-output indicator to the feature vector. Rebuild previous experiments with a new experiment ID before comparing results. Old six-feature bundles will fail the feature check. The synthetic training exercise now uses generator `exercise-v3`.

Only use separately authorized collection data. After review, record `allow_training = true` for a new versioned source in the local source register before staging. Follow [the dataset guide](data/sample/DATASET.md) to validate the source, collect approved runs and stage a private snapshot. Keep the raw databases available for verification. Never grant training permission to the pilot.

```sh
python -m evalbench.pipelines.train --version trial-v1 --run first --later followup --name trial
python -m evalbench.pipelines.train --version trial-v1 --run first --later followup --name trial --verify
```

Replace the example IDs with actual authorized inputs. The optional later run must start after the first and have identical configuration. Only the later test prompts are evaluated. This checks repeatability over time on the same prompts. It cannot demonstrate generalization to a changed workload.

## Reading the report

- Each experiment covers one fixed provider, model version and configuration. The model inputs are character count, UTF-8 byte count, whitespace-delimited word count and task indicators. Identifiers, split labels, references, responses, measured usage and timing are excluded from the feature matrix.
- Prompt families stay together. A normalized prompt cannot appear under different IDs. The reviewed split assignment is fixed before tuning. The report records membership digests, counts, seeds, environment versions, input provenance and grid settings.
- Latency in milliseconds and output token counts use successful requests with observed values. Compare mean absolute error with the training median. Failure probability uses confirmed successes and failures only. Compare Brier score with training prevalence and inspect five equal-width calibration bins. Missing bins are empty. Repetitions contribute separately, so review coverage and prompt balance.
- Initial eligibility requires 60 distinct usable training prompts and 20 in each evaluation partition, with at least three families per partition. Classification also requires five distinct prompts per outcome per partition. Constant training targets are withheld. These are screening thresholds, not a statistical power guarantee.
- Compare 32-tree random forests and CPU XGBoost at depths two and four against a constant baseline. Fit only on training data. Select the lowest validation loss, preferring the baseline on ties. Freeze selection before test and optional temporal evaluation. Do not tune against test scores.
- `insufficient` indicates missing support. `withheld` means the validation choice failed to outperform the baseline on every required holdout. `research_only` still requires independent review of calibration, uncertainty, stability and scope. Training writes only the report.

## Stage portable trees for review

After the smoke experiment, exercise the offline exporter with

```sh
python -m evalbench.pipelines.export --name smoke
```

The command reproduces the named report and refits its validation choices on training rows only. For each eligible target it converts the 32 trees to bounded numeric JSON and checks predictions against the original estimator on every available partition. The local file `mlruns/smoke.trees.json` cannot be served. Use a new experiment name for a new export. Never promote a synthetic model.

For authorized private runs the same command accepts the experiment name. Each target records held-out MAE or Brier score, baseline error and permutation importance. Importance is the mean increase in held-out loss across five seeded shuffles. Task indicators move together. Correlated features can conceal each other's effects. The experiment report digest identifies the exact run.

Training ranges are per task and target. They cannot establish joint coverage or reliability on novel workloads. Review task-level support, hardware, inference settings, latency drift, calibration and source permissions independently before considering release. Remove unsupported targets and tasks. No interval is inferred from test error.
