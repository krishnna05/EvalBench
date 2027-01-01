# Maintaining EvalBench

## Reproduce the development environment

From a clean Python 3.12 or 3.13 virtual environment at the repository root, run

```sh
python -m pip install -r requirements-dev.txt -r requirements-training.txt
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m coverage run -m pytest -q
python -m coverage report
```

The training install enables the optional model tests. Reinstall after changing the package. Each requirements file selects extras from `pyproject.toml` and shares `constraints.txt`. Constraints pin versions without installing unrelated packages.

To refresh the pins, review the direct requirements first, then run the following with uv 0.14.0 and review the diff.

```sh
uv pip compile pyproject.toml --all-extras --universal --python-version 3.12 --no-annotate --no-header --upgrade --output-file constraints.txt
```

Repeat the clean dashboard, data and development installs before merging. The hosted app and Docker build use pip and do not require uv.

## Check the running version

Record the Git revision with `git rev-parse HEAD`, the footer version and the release ID before changing anything. The package version can span multiple commits. Home shows the newest collection age across the release. Individual results may be older. Check Methodology for exact dates, models and revisions. The planner's Rates and assumptions section dates the catalog review. Ages use UTC calendar days. A future date warrants a clock and metadata check.

The dashboard works without credentials, a model server, training tools or approved results. Leave `EVALBENCH_LIVE` unset or off. The dashboard has no live adapter and ignores attempts to enable one. Keep server secrets out of the app. Any future billable route needs separate approval, server-side credentials, an allowlist, enforceable spend caps across restarts, request and concurrency limits, bounded inputs and outputs, timeouts and a privacy review. Keep it disabled whenever enforcement is unavailable.

## Run the local container

From a clean checkout with a Linux Docker engine, run these commands.

```sh
docker compose config --quiet
docker compose up --build --wait
docker compose ps
docker compose logs --tail 50 dashboard
```

Open [the local dashboard](http://127.0.0.1:8501) and follow [preflight](DEPLOYMENT.md#preflight). The health probe checks the server. Exercise the tabs and downloads separately. Compose binds to loopback, uses an unprivileged process and a read-only root with temporary scratch space. The build context excludes private runs, secrets, provider adapters and all optional release artifacts. To ship a future approved artifact, review its exact filename in both `.dockerignore` and the Dockerfile COPY list alongside its pin.

Use `docker compose restart dashboard` to restart the existing image. Rebuild after changes. Use `docker compose down` to stop and remove the local service.

## Diagnose and recover

Dashboard checks emit JSON lines on stderr with event, UTC timestamp, app version, component, elapsed milliseconds and status. These checks omit paths, exceptions, environment values, visitor inputs and model text. Review framework and build logs separately before sharing.

| Status | Action |
| --- | --- |
| ready | Confirm expected provenance and dates before using results. |
| absent | An optional artifact or prerequisite is unapproved. Planning remains available. |
| io_error | Check packaging, permissions and file presence. Restore the reviewed file and retry. |
| verification_failed | Check the exact bytes, schema, release linkage and pins. Validators can also wrap file errors. Keep affected results hidden until resolved. |

Retry buttons rerun the app with the current scenario. If a problem persists, restore the last verified code, dependencies, catalog, pins and artifacts together through a reviewed revert. Never repin an unexplained mismatch. Rebuild the image or reboot the approved hosted deployment after the revert. Repeat preflight, verify the revision and record the incident and recovery outcome. A browser refresh can reset inputs.

## Qualify a candidate

1. Start with a clean full checkout and the installed project. Run `python checks/audit.py`. It scans blobs reachable from HEAD for selected credential patterns and private paths, rejects large blobs and checks the working dashboard against the approval pins. Review the diff, licenses, ignore rules and permissions separately. The pattern check can miss secrets.
2. Verify both workflows on the candidate revision. The Linux matrix requires 90% statement coverage. The dataset job scans full Git history. The dashboard job builds and tests the read-only container, including the public files actually shipped. In a separate environment install `pip-audit==2.10.1` and run `python checks/dependencies.py --release` before tagging. It scans all platform pins in `constraints.txt`. Also audit the installed image and development environments for any packages outside these pins.

   Branch checks warn on [Pillow ImageMath](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) only for Pillow 13.0.0 while the feed lists no fix. The app uses a fixed SVG and does not call ImageMath. Reassess before adding image processing. New findings, incomplete audits and an available fix fail CI. Tags matching `v*` use strict mode and fail on any finding. Update the pin and remove the exception when a fix ships. These checks report status and do not publish a release.
3. Use the commands below from a POSIX shell with Docker, Node and an unused local port 8501. Reserve the Compose project name `evalbench-qualify` for this check. The restart option restarts that project's dashboard. For a running preview without a restart, omit the flag.

```sh
npm install --prefix .tools/qualify --no-save --ignore-scripts playwright@1.66.1 axe-core@4.14.1
.tools/qualify/node_modules/.bin/playwright install chromium --only-shell
docker compose -p evalbench-qualify up --build --wait -d
NODE_PATH="$PWD/.tools/qualify/node_modules" node checks/browser.cjs --restart
docker compose -p evalbench-qualify exec -T dashboard grep -E 'VmRSS|VmHWM' /proc/1/status
docker compose -p evalbench-qualify down
```

The browser check keeps two independent sessions open, exercises the budget calculation and visits each tab using keyboard activation at desktop and phone widths. It checks horizontal overflow and runs automated axe checks on the default tab contents. Review keyboard focus, zoom, assistive technology and populated data views manually before claiming accessibility. Container timing assumes synchronized host and Docker clocks. Record hardware, elapsed times and server peak resident memory separately from browser memory.

Before changing the preview, tag its image locally with the baseline revision. Rehearse restoring it in the isolated Compose project with a temporary image override and `up --no-build --force-recreate --wait -d`. Check the running image ID, health and budget calculation. Repeat without the override to restore the candidate, then stop the project. Keep deployment approval separate.

## Update evidence

1. **Onboard a model.** Record provider, exact model ID, immutable revision, license, hardware, limits and conditions. Verify local execution with cloud fallback disabled. Check the supported adapters and parameters with `python -m evalbench.pipelines.runner --help` in a separate development environment.
2. **Collect a fresh run.** Review the data source and permissions. Use a new run ID with explicit model, revision, hardware and conditions. Run without `--execute` first. Review repeats, retries, timeout, token and attempt quotas. Only use `--execute` with an approved local server. Investigate failed, pending or unknown outcomes and retain the private run database outside Git.
3. **Update prices.** Follow the [catalog checklist](DEPLOYMENT.md#cost-planner). Check identity, effective dates, units, tier and review date. Recalculate the examples and run the pricing and report tests.
4. **Retrain offline.** Follow [training and validation](TRAINING.md). Preserve split boundaries and compare held-out metrics, calibration and input ranges against the previous model. Keep private reports and fixtures outside the public dashboard.
5. **Replace reviewed files.** Follow the [publication checks](DEPLOYMENT.md#public-benchmark-overview) and [methodology](METHODOLOGY.md). Review scope, licenses, text permissions, release IDs and checksums before changing any approval pin. Check dependent history and predictor compatibility. Run both Python test suites, check downloads and replay a report before promotion.
