# EvalBench

**Benchmark models. Predict performance. Optimize decisions.**

EvalBench will help teams compare LLM quality, latency, reliability and cost for a specific workload. The planned Streamlit dashboard will query versioned Parquet snapshots with DuckDB and display Plotly charts. Benchmark collection and training run separately from public analytics.

## Current status

The Streamlit preview includes a budget planner and methodology. Enter a monthly budget, daily request volume and operating days to calculate your spending limit per request. Published benchmarks and predictions are pending.

## Run the preview

From the repository root in a clean Python 3.12 environment, run

```sh
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

Open [localhost:8501](http://localhost:8501). No API keys or model downloads are required. See the [deployment guide](DEPLOYMENT.md) for cloud setup.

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
python -I -c "import evalbench; print(evalbench.__version__)"
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
```

The install builds a package from `src/`. Reinstall after package changes. Use `requirements.txt` alone for runtime checks. Reserve `requirements-training.txt` for a separate offline environment. No credentials, model downloads or external inference services are needed for tests.
