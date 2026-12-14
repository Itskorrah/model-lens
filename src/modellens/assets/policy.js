const gateNames = {
  group_gap: "Largest pass rate gap",
  macro_f1: "Macro F1",
  errors: "Execution errors",
  critical: "Critical failures",
  cases: "Test cases",
  pass_rate: "Pass rate",
  delta: "Pass rate change",
  regressions: "Regressions",
  delta_lower: "Lower confidence bound",
  worst_slice_delta: "Worst group change",
  objective_savings: "Savings vs baseline",
  objective_delta: "Objective change",
  smallest_test_branch: "Smallest route branch",
};
const ruleText = (r) =>
  r.feature ? `${r.feature} = ${r.equals} → ${r.primary}, else ${r.otherwise}` : r.primary;
const gateVal = (key, value) => {
  if (value == null) return "Missing";
  if (key === "objective_savings") key = run.suite.objective;
  if (["group_gap", "delta", "delta_lower", "worst_slice_delta", "objective_delta"].includes(key))
    return pp(value);
  if (key === "pass_rate") return pct(value, 3);
  return metricVal(key, value);
};
function gatesTable(a) {
  return sec(
    title("Release checks", `Test results for ${label(state.target)}`, status(a.accepted)),
    table(
      ["Condition", "#Required", "#Observed", "Result"],
      a.gates
        .map(
          (g) => `<tr><td>${esc(gateNames[g.name] || metricLabels[g.name] || g.name)}</td>
 <td class="numeric">${esc(g.op)} ${gateVal(g.name, g.threshold)}</td><td class="numeric">${gateVal(g.name, g.actual)}</td>
 <td>${g.passed ? badge("Pass", "good") : badge("Fail", "bad")}</td></tr>`,
        )
        .join(""),
      "Release checks",
    ),
  );
}
function plan() {
  const s = report.search;
  if (!s)
    return note(
      "Fixed comparison",
      "This run has no tuning cases. Add a tune split to select among systems or search routing rules.",
    );
  if (!policy)
    return note(
      "No eligible policy",
      "All tuning candidates failed a limit or lacked the selected objective. Check the tuning results below.",
      true,
    );
  const r = policy.rule;
  const branch = (id, title) =>
    `<div class="path"><small>${title}</small><b>${esc(id)}</b><small>${cases.filter((c) => route("selected", c) === id).length} test cases</small></div>`;
  const diagram = r.feature
    ? `<div class="rule"><div class="rule-main"><div class="inline-label">Before the request</div><strong>${esc(r.feature)} = ${esc(r.equals)}?</strong></div>
 <div class="paths">${branch(r.primary, "Yes")}${branch(r.otherwise, "Otherwise")}</div></div>`
    : `<div class="rule">${branch(r.primary, "All requests")}</div>`;
  return `<section class="card pad stack">${title("Selected policy", `${s.eligible} of ${s.considered} policies met tuning limits · ${s.cases} cases`, badge(policy.status, policy.status === "blocked" ? "bad" : "good"))}
 ${diagram}<p>Optimised for <strong>${metricLabels[policy.objective].toLowerCase()}</strong>. Chosen on tuning cases and checked once on the test split.</p>
 <p class="description">${policy.status === "blocked" ? "The selected rule failed verification. No alternative was substituted." : r.feature ? "Counterfactual result from existing observations. Measure routing overhead and interactions before deployment." : "The selected system is fixed across inputs."}</p>
 <div class="tools">${state.target !== "selected" ? `<button class="small-link" data-pick="selected">Show selected checks ${icon("arrow")}</button>` : ""}
 <button class="button" id="policy-export">${icon("down")} Export policy JSON</button></div></section>`;
}
function policyView() {
  const s = report.search,
    a = assessment(state.target),
    d = a.paired,
    k = run.suite.objective;
  const choices = s
    ? sec(
        title(
          "Tuning results",
          `Best ${s.shortlist.length} of ${s.considered} rules · sorted by eligibility and objective`,
        ),
        table(
          ["Rule", "#Pass rate", "#Lost", "#" + metricLabels[k], "Limits"],
          s.shortlist
            .map(
              (
                c,
                i,
              ) => `<tr class="${i === 0 && policy ? "current" : ""}"><td>${esc(ruleText(c.rule))}</td><td class="numeric">${pct(c.rate)}</td>
 <td class="numeric">${c.regressions}</td><td class="numeric">${metricVal(k, c.value)}</td><td>${c.blocked_by.length ? esc(c.blocked_by.join(", ")) : badge("Eligible", "good")}</td></tr>`,
            )
            .join(""),
          "Tuning candidates",
        ),
      )
    : "";
  return `<div class="grid equal"><div class="stack">${plan()}${diagnostics(a)}${a.insights.length ? `<section class="card pad stack"><h2>Where to investigate</h2>${items(a.insights)}</section>` : ""}</div>${gatesTable(a)}</div>
 <section class="card pad stack">${title("Paired evidence", `${label(state.target)} vs ${base} · ${a.metrics.cases} test cases`)}
 <p>${d.wins} fixed · ${d.regressions} regressed · ${d.both_pass} passed both · ${d.both_fail} failed both</p>
 <p>Change <strong>${pp(d.delta)}</strong>. Conservative 95% interval <strong>${pp(d.interval[0])} to ${pp(d.interval[1])}</strong>. Exact two-sided McNemar p = ${fmt(d.p_value, 6)}.</p>
 <p class="description">Intervals assume independent cases. Look for related examples and repeated use of the same holdout. Release limits are engineering decisions, not significance tests.</p></section>${workload()}${choices}`;
}
function detailsView() {
  const a = assessment(state.target),
    m = a.metrics;
  const ids = [
    ["Run", report.run_id],
    ["Dataset", report.dataset_id],
    ["Contract", report.contract_id],
    ["Test set", report.test_id],
    ...run.parent_ids.map((v, i) => ["Parent " + (i + 1), v]),
  ];
  const resources = Object.entries(m.resources)
    .map(
      ([k, v]) =>
        `<tr><td>${metricLabels[k]}</td><td class="numeric">${metricVal(k, v)}</td><td class="numeric">${m.observed[k]} / ${m.attempts}</td></tr>`,
    )
    .join("");
  const scores = Object.entries(m.scores)
    .map(
      ([k, v]) =>
        `<tr><td>${esc(k)}</td><td class="numeric">${fmt(v, 4)}</td><td class="numeric">${m.score_counts[k]}</td></tr>`,
    )
    .join("");
  const failures = Object.entries(m.failures)
    .map(([k, v]) => `<span class="chip">${esc(k)} · ${v}</span>`)
    .join("");
  return `<div class="grid equal"><div class="stack">
 <section class="card pad stack">${title("Experiment", `Suite version ${run.suite.version} · ${run.suite.repeats} attempt(s) per case`)}
 <p>${esc(run.suite.notes)}</p>${items(report.warnings, "warning")}<details><summary>Configuration</summary>${code(run.suite)}</details></section>
 <section class="card pad stack"><h2>Provenance</h2>${run.systems
   .map(
     (
       s,
     ) => `<div class="stack"><div class="chips"><h3>${esc(s.name)}</h3>${badge(s.origin)}<span class="chip">${esc(s.revision)}</span></div><p class="small">${esc(s.notes)}</p>
 ${s.fingerprint ? `<small class="mono">${esc(s.fingerprint)}</small>` : ""}</div>`,
   )
   .join("")}
 <details><summary>Content identities · SHA-256</summary><dl>${ids.map(([k, v]) => `<dt>${esc(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl></details></section>
 </div><div class="stack">
 ${sec(title("Resource coverage", `${label(state.target)} · per attempt`), table(["Resource", "#Value", "#Measured"], resources, "Resource coverage"), "Averages require complete coverage. Missing values are never filled with zero.")}
 ${scores ? sec(title("Retrieval and evidence", "Observed checks only"), table(["Score", "#Mean", "#Checks"], scores, "Retrieval scores")) : ""}
 <section class="card pad stack"><h2>Consistency</h2><p>${m.unstable} cases changed pass status across attempts. ${m.varied} produced different outputs.</p><h3>Failed checks across attempts</h3><div class="chips">${failures || "None"}</div></section></div></div>
 ${note("Local evidence", "This report includes full inputs, outputs, labels and traces. Use model-lens share for an aggregate Markdown summary and review it before distribution.")}`;
}
