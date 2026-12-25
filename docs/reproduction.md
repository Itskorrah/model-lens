# Reproduce Model Lens results

[Study findings](case-study.md) · [Reference outcomes](evidence.json) · [Input licences](../NOTICE.md)

## Reproduce the verification example

From the current checkout, use `uv sync --locked --group browser`, then `uv run --no-sync playwright install chromium`. Run `uv run --no-sync python scripts/verification_screenshot.py`. The script creates a temporary Git repository with the synthetic shop, runs the audit and confirmation commands, and captures the actual offline report for the README. The timestamp changes on every run. See the [audit guide](audit.md) to verify your own projects.

## Check the current study reference

From the current checkout run `uv sync --locked --python 3.13 --extra ml`, then `uv run --no-sync python scripts/reproduce.py --out lens-runs/studies-current --expect docs/evidence.json`. The beta reference records the current CLI version. Its 11 experiment outcomes and monitoring results match the original release. Version-specific checks below use the reference bundled in that tag.

## Rebuild the original v1.0.0 studies

Use Git and [uv](https://docs.astral.sh/uv/). The initial dependency install needs network access. Study execution uses local inputs only.

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/Itskorrah/model-lens.git
cd model-lens
uv sync --locked --python 3.13 --extra ml
uv run --no-sync python scripts/reproduce.py --out lens-runs/studies --expect docs/evidence.json
uv run --no-sync model-lens verify lens-runs/studies/migration/discovery
```

Use a fresh output directory for each run. Open any `report.html` in the result. The [release archive](https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model-lens-evidence-v1.0.0.zip) contains the same structure under `evidence/`. Extract before opening. Compare downloads against `SHA256SUMS` from the [release](https://github.com/Itskorrah/model-lens/releases/tag/v1.0.0) using `sha256sum` on Linux or `Get-FileHash` in PowerShell.

| Output | What runs |
| --- | --- |
| `migration/discovery`, `same-patterns`, `new-patterns` under `migration` | Local deterministic code and bound routing. |
| `directory` | Replay 96 captured local model calls and 48 deterministic lookups. |
| `directory-improved` | Reuse those records and execute the new search function. |
| `directory-challenge` | Replay 48 additional local model calls and execute search on 24 different inputs. |
| `workplace` and `workplace-study.json` | Fit classifiers, run rules, replay 150 model replies, rerank topics and calculate illustrative review hours. |
| `bikeshare/comparison`, three date windows, `trend` and `study.json` | Train models, evaluate chronologically, compute confusion counts, Brier scores and feature diagnostics, then monitor the preselected system. |

The script verifies all 11 evaluation bundles and independently rebuilds the monitoring summary. It compares test identities, case counts, pass totals, paired wins and losses, critical failures, observed steps, tokens, review rates, selection, acceptance and alert text. It excludes clocks, paths, machine timings and mutable run IDs. For a mismatch, inspect the printed difference and generate a separate output without `--expect`. Do not overwrite a reference to hide a discrepancy.

### Run just one study

```sh
uv run --no-sync python examples/migration/verify.py --out lens-runs/code
uv run --no-sync model-lens run examples/directory/suite.toml -o lens-runs/directory
uv run --no-sync python examples/directory/improve.py --out lens-runs/search
uv run --no-sync python examples/directory/challenge.py --out lens-runs/challenge
uv run --no-sync python examples/workplace/study.py --out lens-runs/work
uv run --no-sync python examples/bikeshare/study.py --out lens-runs/bikes
```

The starter and [CI fixtures](../examples/ci/) are illustrative. The directory and workplace recordings contain actual local generations on synthetic inputs. No remote paid provider was used. Workplace replay measures the surrounding local processing separately from inference. The capture JSONL contains the original request latencies. Do not compare replay wall time with live inference.

## Record local model responses

Optional. Supply a trusted [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171) server executable and the [Q4_K_M checkpoint from the pinned Qwen repository](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67). Neither is bundled. The observed GGUF SHA-256 was `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. Check the relevant licence and verify the download before running it.

The original captures used Windows x64 CPU inference, six threads, one slot, 2,048 context tokens, temperature 0, seed 42, a 12-token output cap and alias `qwen-local`. [The helper](../scripts/local_llama.py) starts a temporary loopback server in offline mode, passes its chat endpoint to the script and stops the process. Replace the first two paths with local files.

```sh
uv run --no-sync python scripts/local_llama.py /path/to/llama-server /path/to/model.gguf examples/workplace/record.py --revision "Qwen2.5-0.5B-Instruct Q4_K_M · llama.cpp b13171" --out lens-runs/captures
uv run --no-sync python examples/workplace/study.py --captures lens-runs/captures --out lens-runs/fresh-workplace
uv run --no-sync python scripts/local_llama.py /path/to/llama-server /path/to/model.gguf examples/directory/record.py --out lens-runs/fresh-directory
uv run --no-sync model-lens run lens-runs/fresh-directory/suite.toml -o lens-runs/fresh-replay
uv run --no-sync python scripts/local_llama.py /path/to/llama-server /path/to/model.gguf examples/directory/challenge.py --out lens-runs/fresh-challenge
```

The last command writes a comparison capture. The challenge study reads its pinned [capture directory](../examples/directory/challenge/). Compare fresh observations by ID against that directory, excluding timings. The workplace recording was repeated during development with identical text and token counts across the 150 corresponding calls. A different runtime, processor, prompt template or model build may change generation. Keep fresh observations separate and update revision labels if you change the model.

## Data lineage

[UCI Bike Sharing](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset), Hadi Fanaee-T, 2013, CC BY 4.0. The [source ZIP](https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip) had SHA-256 `b70182d0d0508e9abbb79306ce5c0cec34869000f8220175ac83d11dbe845401`. The original `day.csv` had SHA-256 `a6bcf826782d3c0fbfdcbeead17cd0884185a0dafe8ff10cd48a874ee7ba18be`. Retain the eight columns in the order given by [daily.csv](../examples/bikeshare/daily.csv), all rows, UTF-8 and LF line endings. The study checks the resulting hash, contiguous dates and finite features. The source weather and count fields enter the forecast only as historical observations.

The other datasets were authored for this project. See the [workplace labels](../examples/workplace/enquiries.tsv), [directory catalogue](../examples/directory/services.json) and [migration templates](../src/modellens/demo.py). Treat revised labels, prompts, checks or features as a new experiment. Preserve the original run and its manifest.

## Agent Experiments

Use a current source checkout for this additional example. Leave the v1.0.0 reference outcomes above unchanged. Follow [the guide](agent-experiments.md) for the pinned Docker path. For an entirely local rehearsal on **only** the trusted, original fixture, start in a fresh checkout after `uv sync --locked --python 3.13 --group browser`.

```sh
uv run --no-sync model-lens agent demo -o lens-runs/agent-demo
uv run --no-sync model-lens agent demo --positive --ci -o lens-runs/agent-win
uv run --no-sync python scripts/agent_screenshots.py
uv run --no-sync python examples/agent/history.py lens-runs/parcel
uv run --no-sync model-lens agent calibrate lens-runs/parcel/.model-lens/experiment.toml --repo lens-runs/parcel --allow-exec --trusted-local
uv run --no-sync model-lens agent run lens-runs/parcel/.model-lens/experiment.toml --repo lens-runs/parcel --allow-exec --trusted-local --private --max-attempts 4 -o lens-runs/graded
uv run --no-sync model-lens verify lens-runs/graded
uv run --no-sync model-lens agent replay lens-runs/graded -o lens-runs/replayed
uv run --no-sync model-lens agent export lens-runs/graded --repo lens-runs/parcel --patch -o lens-runs/proposal.patch
git -C lens-runs/parcel apply --check ../proposal.patch
```

Screenshots require Playwright Chromium. On the first execution the fixture earns a recommendation. Reusing the same held-out descriptions is exploratory and blocks normal export. Use `--experimental concise` for a clearly labelled review patch in that case. Run `uv run --no-sync pytest tests/test_agent.py tests/test_agent_providers.py` to exercise fresh temporary histories without using your exposure ledger.

## Native benchmarks

Run the [offline study](native.md#worked-example) and [Docker terminal fixture](native.md#first-codex-benchmark). The separate live command consumes allowance. CI uses only deterministic local fixtures and offline browser tests. `uv run --no-sync python scripts/agent_screenshots.py` captures both synthetic reports. The [CI workflow](../.github/workflows/ci.yml) installs the wheel outside the checkout and checks that the visible test fails, the terminal edit fixes it, and both independent checks pass.
