# InferenceAtlas

**Benchmark models. Predict performance. Optimize decisions.**

InferenceAtlas will help teams compare LLM quality, latency, reliability and cost for a specific workload. The planned Streamlit dashboard will query versioned Parquet snapshots with DuckDB and display Plotly charts. Benchmark collection and training run separately from public analytics.

## Current status

The installable Python package and test infrastructure are available. The dashboard, benchmark data, trained predictors and public deployment are pending.

## Local setup

Use Python 3.12 (deployment target) or 3.13. From the repository root, create and activate an isolated environment.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux or macOS**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

**Install and verify**

```sh
python -m pip install -r requirements-dev.txt
python -m pip check
python -I -c "import inference_atlas as ia; print(ia.__version__)"
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
```

The install builds a package from `src/`. Reinstall after package changes. Use `requirements.txt` alone for runtime checks. Reserve `requirements-training.txt` for a separate offline environment. No credentials, model downloads or external inference services are needed for tests.
