"use strict";
const $ = (q) => document.querySelector(q);
const payload = JSON.parse($("#payload").textContent);
const { run, report } = payload;
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const paths = {
  arrow: "M5 12h14m-6-6 6 6-6 6",
  down: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  check: "M5 12l4 4L19 6",
  cross: "M6 6l12 12M6 18L18 6",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 11v5M12 7h.01",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  list: "M8 5h13M8 12h13M8 19h13M3 5h.1M3 12h.1M3 19h.1",
  route: "M5 19V7m0 0L2 10m3-3 3 3M5 17h6a7 7 0 0 0 7-7V5m-3 3 3-3 3 3",
  groups: "M3 20v-8h4v8zM10 20V4h4v16zM17 20V8h4v12z",
  file: "M5 2h10l5 5v15H5zM14 2v6h6M9 12h7M9 16h5",
  target: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 12h.01",
  steps: "M2 18h6v-6h7V6h7",
  loss: "M20 7v6a5 5 0 0 1-5 5H4m5-5-5 5 5 5M4 5h10",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2",
  dollar: "M12 2v20m5-16H9a4 4 0 0 0 0 8h6a3 3 0 0 1 0 6H6",
  bolt: "m14 2-11 12h8l-1 8 11-12h-8z",
  warning: "M12 3 1 21h22L12 3zM12 9v5m0 3h.01",
  plus: "M5 12h14M12 5v14",
  right: "m9 6 6 6-6 6",
  left: "m15 6-6 6 6 6",
  layers: "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
};
const icon = (name) =>
  `<svg class="icon" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
const fmt = (x, d = 2) =>
  x == null
    ? "—"
    : x === 0
      ? "0"
      : x !== 0 && Math.abs(x) < 10 ** -d
        ? Number(x.toPrecision(3)).toString()
        : x.toLocaleString("en-US", { maximumFractionDigits: d });
const pct = (x, d = 1) => (x == null ? "—" : fmt(x * 100, d) + "%");
const pp = (x) => `${x > 0 ? "+" : ""}${fmt(x * 100, 2)} pp`;
const usd = (x) => (x == null ? "—" : "$" + fmt(x, 6));
const when = (iso) => iso.slice(0, 10) + " · " + iso.slice(11, 16) + " UTC";
const pretty = (x) => (typeof x === "string" ? x : JSON.stringify(x, null, 2));
const code = (x) => `<pre class="output">${esc(pretty(x))}</pre>`;
const badge = (text, cls = "", ico) =>
  `<span class="badge ${cls}">${ico ? icon(ico) : ""}${esc(text)}</span>`;
const status = (ok) => (ok ? badge("Passed", "good", "check") : badge("Blocked", "bad", "cross"));
const sign = (x, text, neutral = "") =>
  `<b class="${x > 0 ? "good" : x < 0 ? "bad" : neutral}">${esc(text)}</b>`;
const stat = (label, value, note, ico = "target") =>
  `<div class="stat"><div class="stat-label">${icon(ico)}${esc(label)}</div><strong>${value}</strong><div class="stat-note">${note}</div></div>`;
const note = (title, text, warn = false) =>
  `<div class="callout${warn ? " warn" : ""}">${icon(warn ? "warning" : "info")}<div><strong>${esc(title)}</strong><p>${esc(text)}</p></div></div>`;
const option = (value, text, active) =>
  `<option value="${esc(value)}" ${active === value ? "selected" : ""}>${esc(text)}</option>`;
const title = (text, desc = "", right = "") =>
  `<div class="title-row"><div><h2>${esc(text)}</h2>${desc ? `<p class="description">${esc(desc)}</p>` : ""}</div>${right}</div>`;
const sec = (header, body, foot = "") =>
  `<section class="card"><div class="section-head">${header}</div>${body}${foot ? `<div class="note">${foot}</div>` : ""}</section>`;
const link = (target, text) =>
  `<button class="small-link" data-tab="${target}">${esc(text)}${icon("arrow")}</button>`;
const table = (heads, rows, label = "Results") =>
  `<div class="scroll"><table aria-label="${esc(label)}"><thead><tr>${heads.map((s) => (s.startsWith("#") ? `<th class="numeric">${esc(s.slice(1))}</th>` : `<th>${s ? esc(s) : '<span class="sr">Inspect</span>'}</th>`)).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
const metricLabels = {
  steps: "Actions",
  latency_ms: "Mean latency",
  p95_ms: "p95 latency",
  tokens: "Tokens",
  cost_usd: "Cost",
  review_rate: "Human review",
  operating_usd: "Operating cost",
  quality: "Pass rate",
  retries: "Retries",
  delegations: "Delegations",
  step_errors: "Action errors",
  denied: "Denied attempts",
};
const metricVal = (k, v) =>
  v == null
    ? "—"
    : k.endsWith("usd")
      ? usd(v)
      : k.endsWith("_ms")
        ? fmt(v, 3) + " ms"
        : k === "review_rate" || k === "quality"
          ? pct(v)
          : fmt(v, 3);
const download = (name, text, type = "application/json") => {
  const a = document.createElement("a"),
    url = URL.createObjectURL(new Blob([text], { type }));
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
const items = (xs, ico = "info") =>
  xs.map((t) => `<div class="item">${icon(ico)}<div>${esc(t)}</div></div>`).join("");
const hashShort = (h) => `<span class="mono">${esc(h.slice(0, 12))}</span>`;
const tabs = [
  ["overview", "Overview", "grid"],
  ["cases", "Cases", "list"],
  ["policy", "Optimisation", "route"],
  ["groups", "Groups", "groups"],
  ["details", "Run details", "file"],
];
const base = run?.suite.baseline;
const policy = report?.policy;
const names = run ? [...run.systems.map((s) => s.name), ...(policy ? ["selected"] : [])] : [];
const label = (n) => (n === "selected" ? "Selected policy" : n);
const assessment = (n) => report.assessments[n];
const candidates = names.filter((n) => n !== base);
const cases = run?.cases.filter((c) => c.split === "test") || [];
const lookup = new Map();
const trialMap = new Map();
if (run) {
  cases.forEach((c, i) => lookup.set(c.id, i));
  for (const name of run.systems.map((s) => s.name)) {
    const byID = new Map();
    for (const t of run.trials[name]) {
      if (!byID.has(t.case_id)) byID.set(t.case_id, []);
      byID.get(t.case_id).push(t);
    }
    for (const list of byID.values()) list.sort((a, b) => a.attempt - b.attempt);
    trialMap.set(name, byID);
  }
}
const state = {
  tab: "overview",
  target: policy ? "selected" : candidates[0] || base,
  filter: "all",
  query: "",
  page: 0,
  group: null,
  caseIndex: 0,
  attempt: 0,
  metric: run?.suite.objective,
  window: payload.history?.windows.length - 1,
};
const route = (n, c) => {
  if (n !== "selected") return n;
  const r = policy.rule;
  return !r.feature || c.features[r.feature] === r.equals ? r.primary : r.otherwise;
};
const attempts = (n, c) => trialMap.get(route(n, c)).get(c.id);
const passed = (t) => !t.error && t.findings.every((f) => f.passed);
const outcome = (n, c) => attempts(n, c).every(passed);
const result = (c, n = state.target) =>
  outcome(n, c) ? (outcome(base, c) ? "same" : "fixed") : outcome(base, c) ? "lost" : "failed";
const colors = ["#75859f", "#d39740", "#3185a8", "#9365a8", "#497659", "#987b60"];
const color = (name) =>
  name === state.target ? "#5747d4" : colors[names.indexOf(name) % colors.length];
const mapLegend = { same: "Both passed", fixed: "Fixed", lost: "Regressed", failed: "Both failed" };
function heading() {
  const a = assessment(state.target);
  $("#heading").innerHTML =
    `<div><div class="identity"><h1>${esc(run.suite.name)}</h1>${status(a.accepted)}</div>
 <div class="subline">${cases.length} test cases <i class="dot"></i> ${report.search ? report.search.cases + " tuning cases" : run.systems.length + " systems"} <i class="dot"></i> ${esc(when(run.created_at))}</div></div>
 ${candidates.length ? `<label class="switch"><span title="Baseline">${esc(base)}</span>${icon("arrow")}<select id="target" aria-label="Comparison system">${candidates.map((n) => option(n, label(n), state.target)).join("")}</select></label>` : ""}`;
  $("#tabs").innerHTML = tabs
    .map(
      ([key, title, ico]) =>
        `<button class="tab${state.tab === key ? " active" : ""}" data-tab="${key}" ${state.tab === key ? 'aria-current="page"' : ""}>${icon(ico)}<span>${title}</span>${key === "cases" ? `<span class="counter">${cases.length}</span>` : ""}</button>`,
    )
    .join("");
}
