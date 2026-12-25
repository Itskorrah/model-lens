# Model Lens

**Would your tests catch a regression?** Model Lens makes one small change at a time in temporary copies of your code, runs your tests, and shows what slipped through. When it finds a missing check, it can write a test patch and prove which change it catches.

Use it after an AI coding agent finishes a task, before a commit, or when reviewing a risky change. The verifier runs locally without model calls, an API key, Docker or an account.

[Quick start](#quick-start) · [Audit guide](docs/audit.md) · [Codex and Claude Code](#codex-and-claude-code) · [Releases](https://github.com/Itskorrah/model-lens/releases)

## A passing test that missed a refund

A checkout test checks that a customer bought four items. The receipt also records two refunds. If the code drops the refunded quantity, the test still passes.

Model Lens proposed `assert actual['refunded'] == 2`. That assertion passed on the original code, failed when the refund disappeared, and passed again after restoration. The number of tests stayed the same. **The test now catches the missing refund.**

[![Confirmation report for the synthetic shop. One simulated regression missed before and caught after adding the refund assertion.](docs/images/audit.png)](docs/images/audit.png)

[Reproduce this example](docs/reproduction.md#reproduce-the-verification-example) with the bundled synthetic shop.

## Quick start

Install the **2.0 beta** with [uv](https://docs.astral.sh/uv/) and Git. The CLI uses Python 3.11 or newer.

```sh
uv tool install --python 3.13 git+https://github.com/Itskorrah/model-lens.git
model-lens try --open
```

Already cloned the repository? Run `uv tool install .` or `python -m pip install .` in a fresh environment. The distribution is `model-lens-eval`. The original v1.0.0 release predates the verifier.

| Project | What you need |
| --- | --- |
| Python | pytest 8.3 or 9 and your project dependencies. Model Lens looks in the project's `.venv` first. Override with `--python PATH`. |
| JavaScript or TypeScript | Node 24+ and self-contained `node:test` files. Try `model-lens try --engine node --open`. Override with `--node PATH`. |

Node must be able to execute your TypeScript directly. The snapshot excludes `node_modules`. There is no package install, build step, type checker, Jest or Vitest runner.

## Check your project

Work from the root of a **trusted Git checkout**. Your tests run with your user permissions and can access the network and filesystem. Review the [execution boundaries](SECURITY.md#local-verification) before running unfamiliar code.

```sh
model-lens audit . --plan
model-lens audit . -o lens-runs/review --open
```

The plan previews the scope and selected tests without executing them. The audit starts from the current diff, including staged and non-ignored untracked files. In a clean checkout it looks for a recent source change. Use a fresh output folder for each run.

To focus on a particular change, substitute your own file and test names.

```sh
model-lens audit . --file billing.py:42 --test tests/test_billing.py
model-lens audit . --file src/score.ts --test tests/score.test.ts
```

### Read the result

| Finding | What to do |
| --- | --- |
| **Test improvement verified** | Review the proposed assertion and check the expected value against your requirements. |
| **Survived** | The selected tests still passed. Look for an input that distinguishes the two versions. The change may be equivalent. |
| **Caught** | An existing assertion failed on the altered copy. Inspect the failure in the report. |
| **Inconclusive or blocked** | Check discovery, imports, coverage, timeouts and unexpected exceptions before drawing conclusions. |

A missed simulation alone cannot establish a production bug. Each report covers only the tests and changes it lists.

### Confirm a patch before applying it

If the audit produced verified improvements, check them together against the wider suite.

```sh
model-lens confirm lens-runs/review --all --plan
model-lens confirm lens-runs/review --all -o lens-runs/checked --open
```

Confirmation removes proposals already covered elsewhere, tests the remaining changes together, and checks the failing assertion lines. A successful comparison exports one `tests.patch` when improvements remain. The checkout must still match the audit. Inspect the patch and check that it applies with `git apply --check lens-runs/checked/tests.patch`.

The verifier leaves your source files alone. Keep reports private until reviewed. They can include test names, local paths, code and example data.

## Codex and Claude Code

After installing the CLI, run the installer for your client.

| Client | Install | Try in a new session |
| --- | --- | --- |
| Codex | `model-lens install-skill` | `$model-lens Check my latest changes and verify any missing tests.` |
| Claude Code | `model-lens install-skill --claude` | `/model-lens Check my latest changes and verify any missing tests.` |

The skill can write a scenario using existing project helpers and ask the verifier to check it. Your coding agent uses its usual allowance. Running the verification commands directly uses no model tokens.

## Documentation

- [Audit and confirmation](docs/audit.md) covers test selection, supported syntax, custom test proposals, budgets, JSON and CI exit codes.
- [Architecture](docs/architecture.md) explains evidence collection and the separation between verification and agent experiments.
- The existing [evaluation SDK](docs/guide.md), [agent benchmarks](docs/native.md), and [replay GitHub Action](action.yml) remain available for separate workflows.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT licence](LICENSE)
