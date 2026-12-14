const pageSize = 40;
function rowProblem(c) {
  const attemptsHere = attempts(state.target, c);
  const failed = attemptsHere.find((t) => !passed(t));
  if (!failed) return "—";
  return (
    failed.error ||
    failed.findings
      .filter((f) => !f.passed)
      .map((f) => f.title)
      .join(", ")
  );
}
function filtered() {
  return cases
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => {
      if (state.group && (c.groups[state.group.field] ?? null) !== state.group.value) return false;
      const t = attempts(state.target, c);
      if (
        state.pair &&
        (c.expected !== run.suite.classification.labels[state.pair[0]] ||
          !t.some((attempt) => classifyAttempt(attempt) === state.pair[1]))
      )
        return false;
      if (Object.hasOwn(diagnosticFilters, state.filter)) {
        if (!t.some((attempt) => matchesDiagnostic(attempt, state.filter))) return false;
      } else if (state.filter === "fail") {
        if (outcome(state.target, c)) return false;
      } else if (state.filter === "unstable") {
        if (t.every(passed) || !t.some(passed)) return false;
      } else if (state.filter === "critical") {
        if (!t.some((o) => o.findings.some((f) => !f.passed && f.critical))) return false;
      } else if (state.filter !== "all" && state.filter !== result(c)) return false;
      return (
        !state.query ||
        [
          c.id,
          pretty(c.input),
          rowProblem(c),
          pretty(c.groups),
          ...t.map((o) => pretty(o.prediction?.output)),
        ]
          .join("\n")
          .toLowerCase()
          .includes(state.query.toLowerCase())
      );
    });
}
function caseList() {
  const list = filtered();
  const total = list.length;
  const last = Math.max(0, Math.ceil(total / pageSize) - 1);
  state.page = Math.min(state.page, last);
  const rows = list
    .slice(state.page * pageSize, (state.page + 1) * pageSize)
    .map(({ c, i }) => {
      const kind = result(c);
      const row = (n) => (outcome(n, c) ? badge("Pass", "good") : badge("Fail", "bad"));
      return `<tr data-case="${i}"><td><button class="mono">${esc(c.id)}</button></td><td class="truncate">${esc(pretty(c.input))}</td>
   <td>${row(base)}</td><td>${row(state.target)}</td><td><i class="swatch ${kind}"></i>${mapLegend[kind]}</td>
   <td class="truncate">${esc(rowProblem(c))}</td><td>${icon("right")}</td></tr>`;
    })
    .join("");
  const pager = `<div class="flex muted small pad"><span>${total} of ${cases.length} cases</span><div class="options">
 <button class="option" data-page="-1" ${state.page ? "" : "disabled"}>Previous</button> ${state.page + 1} / ${last + 1}
 <button class="option" data-page="1" ${state.page === last ? "disabled" : ""}>Next</button></div></div>`;
  return rows
    ? table(
        ["Case", "Input", base, label(state.target), "Outcome", "Failed checks", ""],
        rows,
        "Test cases",
      ) + pager
    : `<div class="empty">No cases match. <button class="brand-color" id="reset">Clear filters</button></div>`;
}
function explorer() {
  const options = {
    all: "All cases",
    fail: "All failing",
    ...mapLegend,
    critical: "Critical failures",
    unstable: "Unstable",
    ...Object.fromEntries(
      Object.entries(diagnosticFilters).filter(([k]) =>
        Object.hasOwn(assessment(state.target).metrics.diagnostics, k),
      ),
    ),
  };
  return `<section class="card"><div class="pad stack">${title("Case explorer", "Compare outputs, checks and execution traces on the same input.", `<button class="button" id="export-cases">${icon("down")} Export filtered cases</button>`)}
 <div class="controls"><input id="search" type="search" placeholder="Search inputs, outputs, IDs and checks" aria-label="Search cases" value="${esc(state.query)}">
 <select id="filter" aria-label="Case outcome">${Object.keys(options)
   .map((k) => option(k, options[k], state.filter))
   .join("")}</select>
 ${state.pair ? `<button id="ungroup" class="option active">${state.pair.map((i) => esc(run.suite.classification.labels[i] ?? "Unclassified")).join(" → ")}${icon("cross")}</button>` : ""}
 ${state.group ? `<button id="ungroup" class="option active">${esc(state.group.field)} · ${esc(state.group.value ?? "Missing")}${icon("cross")}</button>` : ""}</div></div>
 <div id="rows">${caseList()}</div></section>`;
}
// Highlight the bounded edit region on literal full-output comparisons.
function outputDiff(c, t) {
  const value = t.prediction.output;
  const checks = [...run.suite.checks, ...c.checks];
  const mismatch = checks.some(
    (check, i) =>
      check.kind === "exact" && !check.path && check.value === null && !t.findings[i].passed,
  );
  if (
    !mismatch ||
    typeof value !== "string" ||
    typeof c.expected !== "string" ||
    value.length + c.expected.length > 80000
  )
    return code(value);
  const a = Array.from(value),
    b = Array.from(c.expected);
  let left = 0,
    right = 0;
  while (left < a.length && left < b.length && a[left] === b[left]) left++;
  while (
    right < Math.min(a.length, b.length) - left &&
    a[a.length - right - 1] === b[b.length - right - 1]
  )
    right++;
  const cut = a.slice(left, a.length - right).join(""),
    add = b.slice(left, b.length - right).join("");
  return `<div><p class="inline-label">Changes required to match</p><pre class="output">${esc(a.slice(0, left).join(""))}${cut ? `<del>${esc(cut)}</del>` : ""}${add ? `<ins>${esc(add)}</ins>` : ""}${esc(a.slice(a.length - right).join(""))}</pre><details><summary>Actual output</summary>${code(value)}</details></div>`;
}
function prediction(n, c) {
  const t = attempts(n, c)[state.attempt],
    p = t.prediction;
  const head = `<div class="flex"><h2>${esc(label(n))}</h2>${passed(t) ? badge("Pass", "good", "check") : badge("Fail", "bad", "cross")}</div>`;
  if (!p)
    return `<section class="card pad stack">${head}${note("Execution error", t.error, true)}</section>`;
  const stats = [
    p.latency_ms != null && metricVal("latency_ms", p.latency_ms),
    p.steps != null && p.steps.length + " actions",
    p.input_tokens != null &&
      p.output_tokens != null &&
      `${p.input_tokens + p.output_tokens} tokens`,
    p.cost_usd != null && usd(p.cost_usd),
  ].filter(Boolean);
  const checks = t.findings
    .map(
      (
        f,
      ) => `<div class="item ${f.passed ? "good" : "bad"}">${icon(f.passed ? "check" : "cross")}<div><b>${esc(f.title)}</b> ${f.critical ? badge("Critical", f.passed ? "" : "bad") : ""}<small>${esc(f.reason)}</small>
 ${Object.entries(f.metrics)
   .map(([key, value]) => `<span class="chip">${esc(key)} ${fmt(value, 3)}</span>`)
   .join(" ")}</div></div>`,
    )
    .join("");
  const steps = p.steps
    ?.map(
      (s, i) =>
        `<div class="item"><span class="idx">${i + 1}</span><div><b>${esc(s.name)}</b> ${s.kind !== "tool" && s.name !== s.kind ? badge(s.kind) : ""} ${s.status !== "ok" ? badge(s.status, "bad") : ""}<small>${esc([s.agent, s.latency_ms != null ? metricVal("latency_ms", s.latency_ms) : ""].filter(Boolean).join(" · "))}</small><p>${esc(s.detail)}</p></div></div>`,
    )
    .join("");
  return `<section class="card pad stack">${head}
 <p class="small muted">Executed by ${esc(route(n, c))}</p>
 ${outputDiff(c, t)}<div class="chips">${stats.map((s) => `<span class="chip">${s}</span>`).join("")}
 ${p.review == null ? "" : badge(p.review ? "Human review" : "Automated")}</div>
 <h3>Checks</h3>${checks}
 ${p.steps ? `<h3>Action trace</h3><div class="trace">${steps || "<small>No actions</small>"}</div>` : ""}
 ${p.retrieved || p.citations ? `<details open><summary>Retrieval and citations</summary>${code({ retrieved: p.retrieved, citations: p.citations })}</details>` : ""}
 <details><summary>Trial JSON</summary>${code(t)}</details></section>`;
}
function showCase(i, attempt = 0) {
  const modal = $("#detail"),
    c = cases[i];
  state.caseIndex = i;
  state.attempt = attempt;
  const selection = state.tab === "cases" ? filtered().map((x) => x.i) : cases.map((_, k) => k);
  const at = selection.indexOf(i);
  const idx = at < 0 ? 0 : at;
  const controls = `<div class="options"><small>${idx + 1} / ${selection.length}</small>
 <button class="close" aria-label="Previous case" data-next="${selection[idx - 1]}" ${idx === 0 ? "disabled" : ""}>${icon("left")}</button>
 <button class="close" aria-label="Next case" data-next="${selection[idx + 1]}" ${idx >= selection.length - 1 ? "disabled" : ""}>${icon("right")}</button>
 <button class="close" id="close" aria-label="Close inspector" autofocus>${icon("cross")}</button></div>`;
  const tags = Object.entries({ ...c.groups, ...c.features })
    .map(([k, v]) => `<span class="chip">${esc(k)} · ${esc(v)}</span>`)
    .join("");
  const repeats =
    run.suite.repeats > 1
      ? `<select id="attempt" aria-label="Attempt">${attempts(base, c)
          .map((_, k) => option(k, "Attempt " + (k + 1), attempt))
          .join("")}</select>`
      : "";
  modal.innerHTML = `<div class="block dialog-top flex"><div class="chips"><h2 id="detail-title">${esc(c.id)}</h2>${badge(mapLegend[result(c)])}</div>${controls}</div>
 <div class="pad stack"><div class="flex"><div class="chips">${tags}</div>${repeats}</div>
 <div class="grid equal"><div class="stack"><h3>Input</h3>${code(c.input)}</div><div class="stack"><h3>Expected</h3>${code(c.expected)}</div></div>
 ${c.sources.length ? `<div><h3>Relevant sources</h3>${code(c.sources)}</div>` : ""}
 <div class="grid ${state.target === base ? "" : "equal"}">${prediction(base, c)}${state.target === base ? "" : prediction(state.target, c)}</div>
 <details><summary>Evaluation contract for this case</summary>${code([...run.suite.checks, ...c.checks])}</details></div>`;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
function groupView() {
  const slices = assessment(state.target).slices;
  const min = run.suite.limits.min_slice_size;
  if (!slices.length)
    return note(
      "No audit groups",
      "Attach groups to cases to compare outcomes by scenario or cohort. Groups are excluded from system requests.",
    );
  const rows = slices
    .map(
      (
        s,
        i,
      ) => `<tr data-slice="${i}"><td>${esc(s.field)}</td><td><button>${esc(s.value ?? "Missing")}</button> ${s.cases < min ? badge("Small n", "warn") : ""}</td>
 <td class="numeric">${s.cases}</td><td class="numeric">${pct(s.baseline)}</td><td class="numeric">${pct(s.rate)}</td>
 <td class="numeric">${sign(s.delta, pp(s.delta))}</td><td class="numeric">${s.wins}</td><td class="numeric">${s.regressions}</td><td>${icon("right")}</td></tr>`,
    )
    .join("");
  return sec(
    title("Group performance", "Largest declines first · select a group to inspect its cases"),
    table(
      ["Field", "Group", "#Cases", "#Baseline", "#Pass rate", "#Change", "#Fixed", "#Lost", ""],
      rows,
      "Group breakdown",
    ),
    `Groups under ${min} cases are excluded from the slice gate. Differences are descriptive and can reflect sample composition. They are not proof of bias or parity.`,
  );
}
