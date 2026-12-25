# Changelog

## 2.0.0b3 · Verification beta

- Run GitHub workflows on manual dispatch only. Normalize Windows short paths in Python test tracing.

- Confirm verified proposals together on the same checkout. Omit fixes already covered by other tests and export one combined patch after reproducing each remaining failure and restoring the original code.
- Record source positions and patch hashes for reproducibility.

## 2.0.0b2 · Development snapshot

- Audit JavaScript and erasable TypeScript with Node 24+ and node:test. Try the built-in TypeScript example with `model-lens try --engine node`.
- Propose nested assertions and exact threshold tests, including selected conditional returns. Replay observed assertions after restoring the original code.
- Verify a new Node test against local helpers with `--append-test`. Include the location of catching assertions in the report.

## 2.0.0b1 · Development snapshot

- Introduce audit, try, history, optional Codex command evidence and installable Codex and Claude Code skills.
- Check focused pytest assertions against single-expression changes in fresh copies. Export independently tested patches for supported field and boundary cases or new test files.
- Keep the 1.x evaluation commands and evidence formats available.

## Earlier source changes

- Handle Codex Code Mode dispatch events and retain usage for rejected completed turns. Block rankings when exploration is invalid. Clarify signed stock movements in new native Parcel Desk histories.

- [Native benchmarks](docs/native.md) add passive CLI and login diagnostics, ranked Git drafts, an isolated Codex terminal, explicit ChatGPT authentication and per-attempt activity.
- Explore all reasoning profiles with paired outcomes, token and time comparisons, estimated API pricing and Pareto frontiers. Confirm one locked change separately. Existing TOML defaults to structured edits and confirmation. New agent evidence uses v2. Existing bundles remain verifiable.

- Compare frozen coding-agent instructions, skills, models and effort on calibrated Git tasks. Run Codex or Claude Code with explicit permission, or replay the offline Parcel Desk example.
- Inspect paired regressions, export verified proposals and gate saved agent evidence in CI. Existing evaluation commands and v1 bundles remain supported. See the [guide](docs/agent-experiments.md).

## [1.0.0](https://github.com/Itskorrah/model-lens/releases/tag/v1.0.0) · 14 December 2026

First public release.

- Evaluate replay files, Python functions and chat-completions calls with the same CLI and typed Python SDK.
- Combine task checks, schema validation, retrieval, citations, action traces, review obligations and custom scorers.
- Compare paired outcomes, classification errors, group differences, resource use and workload estimates in an offline report.
- Select a system or one-condition route on tuning cases, verify it against held-out limits and bind matching live revisions.
- Compare versioned runs, monitor labelled windows, export regression cases and enforce decisions from a Linux GitHub Action.
- Reproduce four [engineering studies](docs/case-study.md) including real local model captures, traditional ML and unsuccessful interventions.

Python 3.11+ is required. See [security boundaries](SECURITY.md), [measurement limitations](docs/methodology.md) and [third-party notices](NOTICE.md).
