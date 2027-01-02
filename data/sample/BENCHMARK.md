# EvalBench benchmark v2

This English workload contains 400 project-authored synthetic questions with short, deterministic answers. It tests instruction following on four narrow tasks. It contains no model responses or third-party datasets. The [18-row pilot](DATASET.md) remains the default for smoke tests.

| Task | Train | Validation | Test | Scoring rule |
| --- | ---: | ---: | ---: | --- |
| Arithmetic | 60 | 20 | 20 | Signed integer equality, ignoring leading zeros |
| Extraction | 60 | 20 | 20 | Exact case-sensitive code |
| Classification | 60 | 20 | 20 | Case-insensitive yes or no |
| Structured | 60 | 20 | 20 | JSON object with exact fields, types and values |

The scorer strips surrounding whitespace. JSON field order and whitespace are immaterial. Duplicate keys, nested objects, arrays, nulls, floats, markdown fences and extra prose fail. A boolean cannot substitute for an integer. The snapshot identifies this scorer as `exact-json-v2`. Keep v1 and v2 runs in separate snapshots.

## Reproduce

Run these commands at the repository root in a clean Python 3.12 or 3.13 environment.

```sh
python -m pip install -r requirements-data.txt
python -m evalbench.pipelines.benchmark
python -m evalbench.pipelines.prompts --source benchmark-v2 --prepare
python -m evalbench.pipelines.runner --run-id preview --source benchmark-v2 --model example --revision example --hardware cpu --conditions dry-run --quota 800
```

The generator checks the [registered](../../configs/sources.toml) SHA-256 and reproduces [the CSV](benchmark-v2.csv) byte for byte. It uses fixed templates and integer formulas without external inputs. Use `--output candidate.csv` on the generator to create a separate review copy. Existing files are never overwritten by the generator. Register changed content under a new source ID.

The runner command only previews 400 scheduled requests. The 800-attempt limit allows one retry per request. The pilot default of 36 attempts would leave this workload incomplete. See the [runner guide](DATASET.md#preview-a-private-run) before collecting local measurements.

## Interpretation and rights

Each task has ten families of ten prompts. Six families train, two validate and two test. Family membership stays fixed across models and repetitions. Each classification family has five positive and five negative cases. Tests recompute answers from question text and check a mock collection through snapshot verification.

These public templates can appear in training corpora. Related variants share reasoning patterns. Report task and family breakdowns, account for clustering and avoid treating repeated calls or template variants as independent prompts. The two held-out families per task support descriptive comparisons only. No general model ranking or production latency guarantee follows from this dataset.

The source register permits offline evaluation and private predictor training on measured runs. Dashboard publication of results, source text, responses and predictors requires separate review. Check model terms and provenance before release.
