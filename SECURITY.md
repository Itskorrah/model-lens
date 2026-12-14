# Security and data handling

Model Lens 1.x is the current release line. For a sensitive finding, use **Security → Report a vulnerability** on the [repository](https://github.com/Itskorrah/model-lens) if available. If private reporting is unavailable, open a minimal issue requesting a private contact channel. Do not include exploit details, personal information, credentials or private bundles in a public issue.

## Trust boundaries

- Treat evaluation projects, schemas, scorers and adapter code as trusted inputs. Inspect them before use. A Python adapter runs arbitrary code with the calling process's access. The opt-in flag is not a sandbox. Run untrusted systems in a separate restricted environment and import their results.
- `check` parses local inputs without invoking a predictor. CLI chat execution requires explicit endpoint permission. Requests send prompt content and case input to the configured endpoint. Provider charges and retention rules may apply. Avoid credentials in paths, datasets, system notes, trace details or errors. Scope environment credentials narrowly. Do not mix an untrusted adapter with credentials.
- Replay observations may contain hostile text. The renderer embeds escaped data, uses a script hash and requires no remote resources. Only open HTML from a trusted origin. An attacker able to change a report can also change its manifest. Verification checks consistency and rescoring, without authenticating the author or re-executing custom scorers.
- Raw bundles contain inputs, expected answers, outputs, document text, trace metadata and group values. Treat screenshots, JSON exports, failure lists and CI logs as sensitive too. Use access-controlled storage, short retention and data minimisation. `share` excludes identifiers and free text but small aggregates can still disclose information. Review before distribution.
- Tool checks inspect supplied evidence. They cannot prevent an action, detect omitted events or prove resistance to prompt injection. Enforce permissions in the actual tool host. Test refusal, unexpected arguments and recovery against safe fixtures.
- Use isolated, low-privilege CI runners. Avoid exposing secrets to untrusted pull requests. Pin actions and dependencies, review changes to fixtures and never publish raw private evidence by default. Limit case volume and input size to available memory.

This project has automated tests for its controls. It has not received an independent security audit or compliance certification.
