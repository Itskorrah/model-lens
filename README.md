# Model Lens

**Your AI says it's done. Would your tests catch a regression?**

Model Lens runs your tests against small, deliberate changes in disposable copies of your Git checkout. When a change slips through, it tries to write a test that catches it. You get a local report and a patch you can review before touching your code.

No model calls, API key, Docker or account required for the verifier. Install with Python 3.11+. The beta supports Python with pytest and JavaScript or erasable TypeScript with Node’s built-in test runner. Use it after an agent finishes a task, before you commit or during review.

## Try it in a minute

From this checkout with [uv](https://docs.astral.sh/uv/), install the CLI and run a small offline example.

```sh
uv tool install --link-mode copy .
model-lens try --open
```

Alternatively, run `python -m pip install .` in a fresh virtual environment. The distribution is `model-lens-eval`. The similarly named PyPI package `model-lens` is unrelated. The v1 release predates verification.

The example processes a refund. A test checks the original quantity but overlooks the refunded amount. Model Lens drops each field separately. Losing the quantity breaks the test. Losing the refund passes. The report shows the additional assertion and the exact failure it catches.

![Example verification report](docs/images/audit.png)

## Check your own work

At the root of a **trusted** Git project, preview the selection, then run it.

```sh
model-lens audit . --plan
model-lens audit . --open
```

For **JavaScript and TypeScript**, install Node 24+ and try `model-lens try --engine node --open`. A score of 11 passes both `>= 10` and `> 10`. The generated test checks 10 and catches the difference. Use self-contained `node:test` files. The runner skips `node_modules`, package scripts, transpilation and type checking. For mixed projects select `--engine node` or `--engine python`.

For **Python**, Model Lens uses the project's `.venv` if present, otherwise its own interpreter. Use `--python PATH` to select another environment. Your tests execute with your user permissions. **Temporary copies are not a security sandbox.** Review the tests and avoid live integrations. See [execution boundaries](SECURITY.md#local-verification).

To check one behaviour, name its file or line and its tests. For example, run this from the Model Lens checkout.

```sh
model-lens audit . --file src/modellens/agent/native.py:160 --test tests/test_native.py::test_code_mode_dispatch_and_metering --open
```

### Use it inside Codex or Claude Code

```sh
model-lens install-skill
model-lens install-skill --claude
```

Install only for the client you use. In a new session try `$model-lens check my latest changes` in Codex or `/model-lens check my latest changes` in Claude Code. The skill can match changes against your request and propose a test for a surviving change. Using your coding agent consumes its usual allowance.

## What the result means

| Finding | Evidence | Next step |
| --- | --- | --- |
| Test improvement verified | Existing tests passed with a simulated regression. A proposed test passed on the original and failed on the altered copy. | Review whether the expected behaviour is correct, then inspect the patch. |
| Survived | Focused tests still passed. The change could be irrelevant or equivalent. | Check a real input that distinguishes the two versions. |
| Caught | A test assertion failed on the altered copy. | Review the assertion if the failure is surprising. |
| Inconclusive or blocked | Setup, discovery, timing, reachability or a non-assertion error prevented a reliable comparison. | Resolve the cause and rerun. |

**A test gap is different from a production bug.** A report covers the selected tests and expressions only. Keep reports private until reviewed. They contain code fragments and test identifiers.

[Audit guide and CI](docs/audit.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT licence](LICENSE)

### Existing users

The earlier [workflow SDK](docs/guide.md), [benchmark experiments](docs/native.md) and replay GitHub Action remain available. Use `model-lens demo` for the legacy workflow example. The current verifier starts with `model-lens try` and `model-lens audit`.
