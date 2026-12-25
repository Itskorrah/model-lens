# Contributing to Model Lens

Start with a small case where current behaviour is wrong or difficult to understand. Describe what decision the change should affect. Use synthetic data in issues, tests and examples. See [security reporting](SECURITY.md) for sensitive findings.

## Development environment

Use Git, Python 3.11 or later, Node 24+ for the JavaScript and TypeScript tests, and [uv](https://docs.astral.sh/uv/). A checkout can also be installed with `python -m pip install .`. For reproducible development and the ML examples use the lockfile.

```sh
git clone https://github.com/Itskorrah/model-lens.git
cd model-lens
uv sync --locked --python 3.13 --extra ml --group browser
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
uv run --no-sync pytest -q --cov --cov-fail-under=88
uv run --no-sync playwright install chromium webkit
uv build
```

Browser tests are opt-in. On Linux, install Playwright system dependencies as needed. With browsers installed, run each engine.

```sh
LENS_BROWSER=1 uv run --no-sync pytest -m browser -q
LENS_BROWSER=1 LENS_BROWSER_ENGINE=webkit uv run --no-sync pytest -m browser -q
```

In PowerShell use `$env:LENS_BROWSER = "1"` and `$env:LENS_BROWSER_ENGINE = "chromium"` before running `uv run --no-sync pytest -q`. The [test workflow](.github/workflows/ci.yml) exercises the core on Linux and Windows, adds a separate ML job, runs both browser engines on Linux and checks successful and blocked composite-action outcomes.

## When to run GitHub Actions

Use the local checks above by default. Pushes and pull requests do not start Actions. Manually dispatch Test only when a hosted environment is needed. Release builds a package on manual dispatch. Selecting `publish` on main also runs the full test matrix and publishes after both checks and packaging pass. Skip a separate Test run in that case.

For a version change, regenerate the study reference locally and compare all outcomes before updating `docs/evidence.json`. Commit the regenerated metadata only after accounting for any differences.

## Pull requests

- Explain the change, how it affects existing reports and which cases verify it. Keep fixes focused. Include a regression test for incorrect behaviour.
- Keep replay and verification independent of external calls. New adapters need explicit permissions, bounded operations, tests for missing measurements and safe error handling.
- For new checks, document the denominator, empty input behaviour, false positives and false negatives. Update [methods](docs/methodology.md), tests and report labels together.
- For report changes, check narrow and wide layouts, keyboard navigation, untrusted text and offline use. Regenerate the README image with `uv run --no-sync python scripts/verification_screenshot.py`. For the workflow SDK, regenerate examples with `uv run --no-sync python scripts/screenshots.py lens-runs/demo/report.html docs/images` after creating the demo.
- For study changes, [reproduce the suite](docs/reproduction.md) and explain changes to evidence rather than silently updating expected values. Identify imported, simulated and measured observations. Preserve third-party attribution.
- Never commit private runs, personal data, credentials, weights or unlicensed examples. Review generated code and describe material AI assistance in the pull request.

Contributions are accepted under the [MIT licence](LICENSE). Data retains its own [terms](NOTICE.md).
