const assumptions = { volume: 1000, minutes: 6, rate: 40 };
function workloadTable() {
  const { volume, minutes, rate } = assumptions;
  const rows = names
    .map((n) => {
      const m = assessment(n).metrics,
        r = m.resources;
      const reviews = r.review_rate == null ? null : r.review_rate * volume;
      const hours = reviews == null ? null : (reviews * minutes) / 60;
      const labor = hours == null ? null : hours * rate;
      const compute = r.cost_usd == null ? null : volume * r.cost_usd;
      const both = labor == null || compute == null ? null : labor + compute;
      return `<tr class="${n === state.target ? "current" : ""}"><td>${esc(label(n))}</td>
   <td class="numeric">${pct(r.review_rate)}</td><td class="numeric">${fmt(reviews, 1)}</td>
   <td class="numeric">${fmt(hours, 1)}</td><td class="numeric">${usd(labor)}</td>
   <td class="numeric">${usd(compute)}</td><td class="numeric">${usd(both)}</td>
   <td>${status(assessment(n).accepted)}</td></tr>`;
    })
    .join("");
  return table(
    [
      "System",
      "#Review rate",
      "#Reviews",
      "#Hours",
      "#Labour",
      "#System cost",
      "#Combined",
      "Gate",
    ],
    rows,
    "Review workload scenario",
  );
}
function workload() {
  if (!names.some((n) => assessment(n).metrics.resources.review_rate != null)) return "";
  const fields = [
    ["volume", "Requests", 100000000],
    ["minutes", "Minutes per review", 1440],
    ["rate", "Labour per hour (USD)", 1000000],
  ];
  const inputs = fields
    .map(
      ([k, title, limit]) => `<label class="planner"><span class="inline-label">${title}</span>
  <input type="number" min="0" step="${k === "volume" ? 1 : "any"}" max="${limit}" required data-param="${k}" value="${assumptions[k]}"></label>`,
    )
    .join("");
  return sec(
    title("Review workload", "Illustrative assumptions · edit to estimate staff time and cost"),
    `<div class="options planning">${inputs}</div><div id="workload" aria-live="polite">${workloadTable()}</div>`,
    "Scales the observed review rate to the requested volume. A dash indicates missing data. Excludes fixed costs, review accuracy and downstream consequences. This calculation does not change selection or gates.",
  );
}
const diagnosticFilters = {
  retrieval_miss: "Retrieval misses",
  answer_failed_after_hit: "Output failed despite retrieval",
  citation_failed_after_hit: "Citation failed despite retrieval",
  attempts_with_retry: "Attempts with retries",
  passed_after_retry: "Passed after retries",
};
function matchesDiagnostic(t, key) {
  const retrieval = t.findings.filter((f) => f.kind === "retrieval");
  const found = retrieval.length && retrieval.every((f) => f.passed);
  const retry = t.prediction?.steps?.some((s) => s.kind === "retry");
  if (key === "attempts_with_retry") return retry;
  if (key === "passed_after_retry") return retry && passed(t);
  if (key === "retrieval_miss") return retrieval.length && !found;
  if (key === "citation_failed_after_hit")
    return found && t.findings.some((f) => f.kind === "citations" && !f.passed);
  if (key === "answer_failed_after_hit")
    return (
      found &&
      t.findings.some(
        (f) => ["exact", "contains", "absent", "schema", "one_of"].includes(f.kind) && !f.passed,
      )
    );
  return false;
}
function diagnostics(a) {
  const values = Object.entries(a.metrics.diagnostics).filter(([k]) => diagnosticFilters[k]);
  if (!values.length) return "";
  const controls = values
    .map(
      ([k, v]) =>
        `<button class="option" data-filter="${k}">${esc(diagnosticFilters[k])} · ${v} ${icon("right")}</button>`,
    )
    .join("");
  return `<section class="card pad stack">${title("Investigate attempts", "Counts may overlap. Select a signal to see matching cases.")}<div class="options">${controls}</div></section>`;
}
