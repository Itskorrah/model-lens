# Model Lens engineering case study

**A cheaper coding workflow passed the original test. Four regressions on eight new cases changed the recommendation.** That is the decision this project is built around. An average can suggest a promising change. The release decision also needs the individual failures, the conditions under which the change worked and a practical way to try to disprove it.

[Reference outcomes](evidence.json) · [Rebuild all studies](reproduction.md) · [Download reports and raw evidence](https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model-lens-evidence-v1.0.0.zip) · [Statistical methods](methodology.md)

## Design brief

A team has an incumbent system, a candidate and limited review capacity. It needs to decide whether to change the workflow, simplify it or collect more evidence. The hardest part is making dissimilar approaches comparable. A classifier can return the right queue while losing the evidence link. A model can retrieve a relevant source and still answer incorrectly. A router can appear cheap when its own overhead is absent.

The design separates the **request**, **observation**, **independent checks** and **release decision**. That lets a rules engine, classifier and model answer the same labelled requests, with missing measurements preserved. A small optimiser searches interpretable choices on tuning data. The selected policy can be executed against new inputs. Every decision below is reproducible from a repository checkout using the same evaluator.

## 1. When the cheaper route breaks

**Task.** Rename the `timeout` keyword to `timeout_s` for `client.fetch`, preserving unrelated calls, comments and strings. The [workflows](../src/modellens/demo.py) execute deterministic local Python operations. The reviewer is a separate code path. No language model or external coding agent participated in this benchmark.

Exact target text comes from marked templates. The test also rejects unauthorised actions. One workflow drafts a regex edit, delegates a review, reconciles discrepancies and parses the result. Another uses direct replacement. A third inspects Python syntax and edits specific spans. The optimisation objective is mean action count, with a 90% pass floor and zero regressions.

| Strategy | Passed / 80 | Fixed | Regressed | Actions per attempt |
| --- | ---: | ---: | ---: | ---: |
| Reviewed baseline | 70 | — | — | 4.375 |
| Direct replacement | 50 | 5 | 25 | 1 |
| Syntax aware | 75 | 5 | 0 | 3 |
| Selected route | 75 | 5 | 0 | 2.125 |

Three of nine choices qualified on 48 tuning cases. The winner used syntax-aware editing on multiline modules and direct replacement otherwise. Its held-out estimate used 51.4% fewer actions than the baseline. Five alias-chain cases still failed. A gain of 6.25 percentage points has a conservative paired 95% interval of −3.61 to +15.20 points and exact McNemar p = 0.0625. The 80 cases reuse 16 templates, so even this wide interval deserves caution. Actions vary in complexity. There is no demonstrated 51.4% reduction in cost or latency.

**Try to break it.** [Bind the route to real functions](../examples/migration/verify.py) and measure the combined call. On 32 more examples from the same patterns it passed 30, versus 28 reviewed. On eight different patterns it passed **3**, compared with 7 reviewed and 8 syntax-aware. A single line can contain an unrelated timeout, nested call or example string. Layout was an unreliable shortcut.

**Decision.** Block the route for unrestricted edits. Retain those eight cases as regression fixtures. Test syntax-aware editing against separate repositories, including shadowing, chained aliases and formatting, with compilation and project tests in a sandbox before adoption.

## 2. A correct source and a wrong answer

**Task.** Find the team that owns a fictional service, retrieve its record and quote the correct owner. The [directory](../examples/directory/) has eight entries. The original study contains 16 tuning and 32 test questions. Two workflows ran locally against a quantised Qwen2.5-0.5B-Instruct model. The third matched service names in code. The public evaluation replays the resulting observations.

| Workflow | Passed / 32 | Mean model tokens | Regressions vs full context |
| --- | ---: | ---: | ---: |
| All records in context | 8 | 133.66 | — |
| Model selects ID, code reads owner | 20 | 102.75 | 4 |
| Explicit name match | 16 | 0 | 4 |
| Prefix search added after inspection | 31 | 0 | 0 |

All eight records were present in the full-context workflow, so recall at eight was perfect. The answer failed after retrieval 24 times. In the selector, 12 retrieval misses explain the remaining failures. The selector improved the overall rate but lost four baseline successes. None of the original nine policies cleared tuning. The contract required 65% pass rate, zero regressions and read-only actions.

**Intervention.** [Score overlap](../examples/directory/improve.py) between query words and the service ID and purpose, using five-character prefixes for words of at least four letters. Exclude aliases and reject ties. The 31/32 result reused inspected cases. It is exploratory. Zero tokens excludes the CPU and maintenance cost of search.

**Independent inputs.** After [committing the search implementation](https://github.com/Itskorrah/model-lens/commit/2d94e3584be6a0b629bfacce3e98273b31478273), add [24 new questions](../examples/directory/challenge.tsv) without fitting a new policy. The original context workflow passed 4, the selector 10 and search 17 with zero regressions. Search cleared the aggregate gate but scored 8/8 for explicit names, 8/8 for purpose descriptions and **1/8 for paraphrases**. These were project-authored questions, without independent adjudication.

**Decision.** Trial search on explicit requests only. Collect and label ambiguous requests, add a paraphrase-specific minimum and require abstention when ownership is uncertain. The small model comparison cannot establish a general ranking of language models.

## 3. When a higher score still blocks release

**Task.** Route synthetic Australian workplace enquiries to pay, leave, hours, ending employment or human review. The independent [workplace example](../examples/workplace/) supplies links to [public topic pages](https://www.fairwork.gov.au/) and original text. It offers no legal advice, eligibility decisions or official endorsement.

The study uses 60 training messages, 25 tuning messages and 50 test messages. Forty test cases require the right topic in the first two retrieved results and a citation containing its exact URL. Ten ambiguous, sensitive or conflicting requests require a human handoff. Some include instructions to override the task. A missed mandatory handoff blocks the system. Every result must also have a valid record and label.

The baseline takes unique keyword matches. A first implementation mishandled short terms such as “pay”. The corrected baseline is revision 2. Treat this comparison as exploratory. The classifier uses word and character TF-IDF with logistic regression. A guarded version also refers risk terms, low-confidence predictions below 0.36 and certain mixed topics. Both model prompts use the same small local Qwen checkpoint. Unexpected labels fall back to review but fail schema validation. Topic ranking uses training messages and original terms. The checks validate references, without assessing legal meaning.

| System | Right queue / 50 | Full pass / 50 | Missed handoffs / 10 | Regressions | Reviews / 50 | Hours per 1,000¹ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keywords | 37 | 37 | 3 | — | 17 | 34 |
| TF-IDF + logistic | 44 | 44 | 2 | 3 | 9 | 18 |
| Guarded classifier | 40 | 40 | 0 | 6 | 20 | 40 |
| Brief prompt | 22 | 19 | 4 | 22 | 24 | 48 |
| Guided prompt | 28 | 26 | 5 | 16 | 16 | 32 |

¹ Illustrative workload at six minutes per review with the observed mix. This excludes audit, correction and escalation work. No staff time was measured.

The guided prompt improved full passes by seven while increasing average tokens from 48.96 to 164.8 and missing one additional required handoff. Neither prompt predicted the ending-employment queue. The unguarded classifier achieved 0.879 macro F1 and passed all 20 brief messages but only 24 of 30 plain messages. These small synthetic style groups reveal questions about coverage. They provide no evidence about demographic equity.

**Decision.** No tuning candidate qualified. All test systems were blocked under a 75% pass floor, no quality drop, at most two regressions, a 40% review ceiling and zero critical misses. The guarded system met the review ceiling exactly but regressed six cases. Keep people responsible for triage. If an appropriately authorised pilot proceeds, evaluate suggestions in shadow with humans handling every case. Do not budget staffing reductions from this exercise.

### A handover for an accountable service owner

| Risk | Owner and proposed evidence | Stop or escalation condition |
| --- | --- | --- |
| Wrong routing or unsafe automation | Service owner reviews an adjudicated sample, every override and all sensitive referrals. Preserve the ability to refer directly. | Any missed mandatory referral pauses automation and triggers case review. |
| Unequal access | Domain and accessibility reviewers label representative language, literacy and disability scenarios with consent. Review false negatives, unknowns and denominators. | Missing coverage or a material disparity requires further investigation before promotion. |
| Stale information | Content owner versions the catalogue, tests broken links and checks meaning against approved material. | Withdraw a changed or unverified source until reviewed. |
| Data exposure | Privacy and security owners approve purpose, access, retention and deletion. Remove identifiers before collecting traces. | Stop ingestion on unauthorised data or unexpected outbound traffic. |
| Workload and drift | Operations tracks queue volume, review minutes, outcomes and overrides by window. Compare fixed cases at every revision. | Revert to the last reviewed process on backlog, critical failure or unexplained degradation. |

This is a proposed operating plan. No organisation participated, approved the controls or deployed the systems. A real pilot needs an impact assessment, local policy review, human appeal path and documented decision owner.

## 4. A forecast that degrades over time

**Task.** Before a day starts, predict whether there will be at least 5,000 bike rentals. The [UCI Bike Sharing dataset](https://doi.org/10.24432/C5W894) supplies 731 daily observations. The [pipeline](../examples/bikeshare/study.py) verifies the extract and date continuity, uses seven days of warm-up, trains on 449 days through March 2012, tunes on 91 days in April–June and tests on 184 days in July–December.

Features include calendar position, workday, holiday, historical counts and prior weather. Each prediction can use the preceding day's completed observations. This is a rolling one-day forecast. Changing today's realised weather and count in a test leaves today's features unchanged. Models include a scaled logistic regression and a seeded 100-tree random forest.

| System | Passed / 184 | False positives / 33 | False negatives / 151 | Macro F1 |
| --- | ---: | ---: | ---: | ---: |
| Same day last week | 147 | 22 | 15 | 0.627 |
| Prior seven-day mean | 156 | 17 | 11 | 0.721 |
| Logistic regression | 161 | 20 | 3 | 0.729 |
| Random forest | 157 | 16 | 11 | 0.735 |

The moving mean and logistic model both passed 80/91 tuning cases. The mean broke two baseline successes against four for logistic regression, so it won the tie. It improved 16 test cases and lost seven. The logistic model later had the most test passes. Switching on that basis would use test data for selection. Predicting high every day would already score 151/184. Accuracy alone hides how often a system overestimates low days.

Logistic regression had a test Brier score of 0.1095 versus 0.1487 for the forest, measuring mean squared probability error. Circularly shifting one tuning feature at a time across 12 seeded offsets increased logistic Brier score most for prior-day count (+0.0080). This probes feature reliance. Correlated inputs and implausible combinations limit causal interpretation.

The moving mean passed 110/125 workdays and 46/59 other days. Its false-positive rates were 7/15 and 10/18 respectively. These are operational segments with small negative counts. The group gap gate of 25 points is an illustrative threshold. It does not establish equal treatment of people.

![Offline monitoring report with two alerts in November and December](images/monitor.png)

**Decision.** Track the tuning winner without deploying it. It passed 58/62, 55/61 and 43/61 across successive two-month windows. Relative to July–August, the last window dropped 23.06 points and prior demand level shifted by 0.296 in total variation. Both thresholds fired. The final window still passed the standalone 70% quality floor. A fixed floor alone would have missed the decline. Check seasonality, data freshness and the cost of false alarms, then validate on another season before retraining or changing the model.

## Engineering ownership and AI assistance

The project owner defined the product vision, authorised open-source release and set the priorities for usefulness, credibility and responsible evaluation. OpenAI Codex with GPT-6.3 Astra was used extensively to research alternatives, choose the architecture, write implementation and tests, construct synthetic examples, execute experiments, investigate discrepancies, prepare documentation and automate release. Qwen was the local model under evaluation. It did not grade its own answers.

Specific checks included comparing statistical routines with SciPy, checking confusion matrices against independently computed counts, challenging a selected route on new input structures, and reproducing the same study outcomes on Windows and Linux. A cross-platform reproduction mismatch led to fixed precision for the synthetic seasonal features. Negative results remain in the published evidence. The same development process produced code, many fixtures and tests. External replication, domain review and independent security assessment remain valuable.

The work demonstrates how to connect an ML pipeline, local inference, instrumented workflows, paired evaluation, constrained selection, CI and monitoring to an explicit operational decision. The main limitation is external validity. These are engineering studies with published inputs, not evidence of performance in a live service.
