# EvalBench deployment

The preview runs as one Streamlit process. The public budget planner uses visitor inputs in memory. There are no model calls, credentials, persistent database or training tasks. A hosted URL has yet to be verified.

## Preflight

1. Follow [local setup](README.md#local-setup) and run the tests. In a separate clean Python 3.12 environment install only `requirements.txt`. It installs the local `evalbench` package, Streamlit, DuckDB and PyArrow. The preview does not load local snapshots.
2. Run `python -m streamlit run streamlit_app.py` from the repository root. Check `/_stcore/health` for `ok`, then open the app and test all tabs. A $60 budget with 500 requests daily over 20 days should yield $6 per 1,000 requests.
3. Review changes and GitHub Actions. Under repository settings, protect main with a required pull request and both Python matrix checks after they have run. Verify enforcement before relying on it. Connected main pushes can trigger updates immediately.

## Community Cloud

After deployment approval, follow the [official deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

1. Sign into Community Cloud with GitHub and choose **Create app**. Select the existing repository option.
2. Choose [krishnna05/EvalBench](https://github.com/krishnna05/EvalBench), branch `main`, file `streamlit_app.py`. Select Python 3.12 in Advanced settings. Leave secrets empty.
3. Confirm public visibility and subdomain before deploying. Prefer `evalbench` if available. Confirm any alternative with the owner.
4. Check logs for successful installation. Test signed out on desktop and mobile, including an input change, benchmark availability notice, methodology and repository link. Retest after sleep before publishing a verified URL.

## Operations

[Streamlit documents](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app) sleep after 12 hours of inactivity and approximate, changeable limits of 690 MB–2.7 GB memory and 0.078–2 CPU cores. Expect wake delays. Avoid keep-alives and paid services.

For import failures check the branch, Python version, root requirements file and package installation. For startup errors inspect sanitized build logs and use the workspace reboot command. Revert a failing update through a reviewed Git revert, then repeat the signed-out checks. No benchmark or model artifacts are required for this preview.
