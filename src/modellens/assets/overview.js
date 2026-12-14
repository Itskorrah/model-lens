function comparisonNote(x, b, k) {
  if (x == null || b == null) return "Incomplete measurements";
  if (!b || Math.abs(x - b) < 1e-10) return x === b ? "Unchanged" : `Baseline ${metricVal(k, b)}`;
  return `${sign(b - x, `${x < b ? "↓" : "↑"} ${pct(Math.abs(x / b - 1))}`)} from ${metricVal(k, b)}`;
}
function stats(a) {
  const m = a.metrics,
    p = a.paired,
    b = assessment(base).metrics;
  const key = [run.suite.objective, "steps", "tokens", "cost_usd", "review_rate"].find(
    (k) => k !== "quality" && k !== "latency_ms" && m.resources[k] != null,
  );
  const lastKey =
    m.resources.p95_ms != null
      ? "p95_ms"
      : ["cost_usd", "tokens", "steps", "review_rate"].find(
          (k) => k !== key && m.resources[k] != null,
        );
  const resource = (k) =>
    stat(
      metricLabels[k] + (k === "steps" || k === "tokens" ? " / run" : ""),
      metricVal(k, m.resources[k]),
      comparisonNote(m.resources[k], b.resources[k], k),
      k.endsWith("_ms") ? "clock" : k.endsWith("usd") ? "dollar" : "steps",
    );
  return `<div class="stats">${stat("Pass rate", pct(m.rate), `${sign(p.delta, pp(p.delta))} vs ${pct(b.rate)} baseline`)}
 ${key ? resource(key) : stat("Passed", `${m.passed}<small>/ ${m.cases}</small>`, "All attempts required", "check")}
 ${stat("Regressions", fmt(p.regressions), `${sign(p.wins, `${p.wins} fixed`)} · ${p.both_fail} still failing`, "loss")}
 ${lastKey ? resource(lastKey) : stat("Critical failures", m.critical, `${m.errors} execution errors`, "warning")}</div>`;
}
function tradeoffs() {
  const keys = [
    "steps",
    "tokens",
    "cost_usd",
    "latency_ms",
    "p95_ms",
    "operating_usd",
    "review_rate",
  ].filter((k) => names.filter((n) => assessment(n).metrics.resources[k] != null).length >= 2);
  if (!keys.length) return passBars();
  if (!keys.includes(state.metric)) state.metric = keys[0];
  const k = state.metric;
  const points = names
    .map((n) => ({ n, x: assessment(n).metrics.resources[k], y: assessment(n).metrics.rate * 100 }))
    .filter((p) => p.x != null);
  const narrow = window.innerWidth <= 600;
  const W = narrow ? 360 : 550,
    H = narrow ? 236 : 219,
    L = narrow ? 45 : 48,
    T = 29,
    R = W - 20,
    B = H - 35;
  const rawMax = Math.max(...points.map((p) => p.x));
  const unit = rawMax > 0 ? 10 ** Math.floor(Math.log10(rawMax)) : 1;
  const max = rawMax ? (Math.ceil(((rawMax * 1.03) / unit) * 2) * unit) / 2 : 1;
  const nx = narrow ? 3 : 5;
  const bottom = Math.max(
    0,
    Math.min(80, Math.floor((Math.min(...points.map((p) => p.y)) - 3) / 10) * 10),
  );
  const X = (x) => L + (x / max) * (R - L),
    Y = (y) => B - ((y - bottom) / (100 - bottom)) * (B - T);
  let lines = "",
    dots = "";
  for (let i = 0; i <= 4; i++) {
    const v = bottom + ((100 - bottom) * i) / 4,
      y = Y(v);
    lines += `<line x1="${L}" x2="${R}" y1="${y}" y2="${y}" class="${i ? "gridline" : "axis"}"/>
   <text x="${L - 9}" y="${y + 4}" text-anchor="end">${fmt(v)}%</text>`;
  }
  for (let i = 0; i <= nx; i++) {
    const tick = (i * max) / nx;
    lines += `<text x="${X(tick)}" y="${B + 22}" text-anchor="${i === nx ? "end" : "middle"}">${fmt(Number(tick.toPrecision(3)), 5)}</text>`;
  }
  const p0 = points.find((p) => p.n === base),
    p1 = points.find((p) => p.n === state.target);
  if (p0 && p1)
    lines += `<line x1="${X(p0.x)}" y1="${Y(p0.y)}" x2="${X(p1.x)}" y2="${Y(p1.y)}" stroke="#8580d5" stroke-width="1.7" stroke-dasharray="6 4"/>`;
  const boxes = [];
  points.sort((a, b) => Number(b.n === state.target) - Number(a.n === state.target));
  for (const p of points) {
    const x = X(p.x),
      y = Y(p.y),
      active = p.n === state.target;
    const full = label(p.n),
      text =
        narrow && p.n === "selected"
          ? "Selected"
          : full.length > 19
            ? full.slice(0, 17) + "…"
            : full;
    const width = text.length * 7.3;
    let textEl = "";
    for (const [dx, dy] of [
      [0, -16],
      [0, 25],
      [15, 4],
      [-15, 4],
      [0, -35],
      [0, 44],
    ]) {
      const tx = Math.max(
          L + width / 2,
          Math.min(R - width / 2, x + dx + (dx ? (Math.sign(dx) * width) / 2 : 0)),
        ),
        ty = y + dy;
      if (
        ty < 12 ||
        ty > B + 5 ||
        boxes.some((b) => Math.abs(b.y - ty) < 17 && Math.abs(b.x - tx) < (width + b.w) / 2 + 4)
      )
        continue;
      if (
        points.some((q) => Math.abs(Y(q.y) - ty + 4) < 15 && Math.abs(X(q.x) - tx) < width / 2 + 4)
      )
        continue;
      boxes.push({ x: tx, y: ty, w: width });
      textEl = `<text x="${tx}" y="${ty}" text-anchor="middle" class="label${active ? " highlight" : ""}">${esc(text)}</text>`;
      break;
    }
    dots =
      `<g class="point" ${p.n !== base ? `data-pick="${esc(p.n)}" role="button" tabindex="0"` : ""}><title>${esc(full)} · ${pct(p.y / 100)} · ${metricVal(k, p.x)}</title>
    ${active ? `<circle cx="${x}" cy="${y}" r="11.5" fill="#e4e1ff"/>` : ""}
    <circle class="marker" cx="${x}" cy="${y}" r="${active ? 7 : 5.5}" fill="${color(p.n)}" stroke="white" stroke-width="1.6"/>${textEl}</g>` +
      dots;
  }
  const choice = `<select id="axis" aria-label="Chart resource">${keys.map((key) => option(key, metricLabels[key], k)).join("")}</select>`;
  const units = k.endsWith("usd")
    ? " (USD)"
    : k.endsWith("_ms")
      ? " (ms)"
      : k === "review_rate"
        ? " (fraction)"
        : "";
  return `<section class="card pad">${title("Quality vs effort", `Pass rate by ${metricLabels[k].toLowerCase()}${units} · upper left is better`, choice)}
 <div class="chart-box"><svg class="chart" role="group" aria-label="Pass rate by ${esc(metricLabels[k])}" viewBox="0 0 ${W} ${H}">${lines}${dots}</svg></div></section>`;
}
function passBars() {
  return `<section class="card pad stack">${title("Pass rates", "95% Wilson intervals by system")}${names
    .map((n) => {
      const m = assessment(n).metrics;
      return `<div><div class="flex"><b>${esc(label(n))}</b><small>${pct(m.interval[0])} – ${pct(m.interval[1])}</small></div><div class="flex"><span style="flex:1;background:#eff2f6;border-radius:4px;overflow:hidden"><span style="display:block;width:${m.rate * 100}%;background:${color(n)};height:9px"></span></span><b>${pct(m.rate)}</b></div></div>`;
    })
    .join("")}</section>`;
}
function caseMap(a) {
  const group = a.paired;
  const count = {
    same: group.both_pass,
    fixed: group.wins,
    lost: group.regressions,
    failed: group.both_fail,
  };
  const max = 160,
    cols = Math.min(
      window.innerWidth < 600 ? 10 : 20,
      Math.max(8, Math.ceil(Math.sqrt(Math.min(cases.length, max) * 3))),
    );
  const cells = cases
    .slice(0, max)
    .map((c, i) => {
      const kind = result(c);
      const title = esc(`${c.id} · ${mapLegend[kind]}`);
      return `<button class="cell ${kind}" data-case="${i}" title="${title}" aria-label="${title}">${kind === "same" ? "" : icon(kind === "lost" ? "loss" : kind === "fixed" ? "check" : "cross")}</button>`;
    })
    .join("");
  const legend = Object.entries(mapLegend)
    .map(
      ([kind, text]) =>
        `<button data-filter="${kind}"><i class="${kind}"></i>${text} <b>${count[kind]}</b></button>`,
    )
    .join("");
  return `<section class="card pad case-card">${title("Case outcomes", cases.length > max ? `First ${max} cases shown · counts cover all ${cases.length}` : "One tile per test case · select to inspect", link("cases", "Explore"))}
 <div class="map" style="grid-template-columns:repeat(${cols},minmax(0,1fr))">${cells}</div>
 <div class="legend">${legend}</div></section>`;
}
function systemsTable() {
  const columns = ["steps", "tokens", "cost_usd", "operating_usd", "review_rate", "p95_ms"].filter(
    (k) => names.some((n) => assessment(n).metrics.resources[k] != null),
  );
  const heads = [
    "System",
    "#Pass rate",
    "#Change",
    "#Lost",
    ...columns.map((k) => "#" + metricLabels[k]),
    "Gate",
  ];
  const rows = names
    .map((n) => {
      const a = assessment(n),
        m = a.metrics,
        active = n === state.target,
        isBase = n === base;
      const labelText = `<span class="swatch" style="background:${color(n)}"></span>${esc(label(n))}`;
      return `<tr class="${active ? "current" : ""}" ${isBase ? "" : `data-pick="${esc(n)}"`}><td>${isBase ? labelText + " &nbsp;" + badge("Baseline") : `<button>${labelText}</button>`}</td>
   <td class="numeric"><span class="level"><i style="width:${m.rate * 100}%"></i></span><b>${pct(m.rate)}</b></td>
   <td class="numeric">${isBase ? "—" : sign(a.paired.delta, pp(a.paired.delta))}</td><td class="numeric">${isBase ? "—" : a.paired.regressions}</td>
   ${columns.map((k) => `<td class="numeric">${metricVal(k, m.resources[k])}</td>`).join("")}<td>${status(a.accepted)}</td></tr>`;
    })
    .join("");
  return sec(
    title(
      "System comparison",
      "Test cases only · select an alternative to update the report",
      link("policy", "View decision"),
    ),
    table(heads, rows, "System comparison"),
    "A case passes when all checks pass on every attempt. Resource means use individual attempts. A dash indicates unavailable or incomplete data.",
  );
}
function overview() {
  const a = assessment(state.target),
    d = a.paired;
  const chosen = policy && state.target === "selected";
  const reason = a.gates
    .filter((g) => !g.passed)
    .map((g) => g.name)
    .join(", ");
  const decision = !a.accepted
    ? note(
        "Release checks blocked",
        `Failed limits: ${reason}. Review the decision and individual failures.`,
        true,
      )
    : "";
  const caution =
    report.search && !policy
      ? note(
          "No eligible tuning policy",
          "The comparison below is exploratory. No candidate met all tuning requirements.",
          true,
        )
      : "";
  const source =
    chosen && policy.rule.feature ? `Routed by ${policy.rule.feature} using existing traces. ` : "";
  const interval =
    state.target === base
      ? `95% Wilson interval ${pct(a.metrics.interval[0])} to ${pct(a.metrics.interval[1])}.`
      : `${source}Paired 95% interval ${pp(d.interval[0])} to ${pp(d.interval[1])}. ${d.interval[0] <= 0 && d.interval[1] >= 0 ? "The interval includes no change. " : ""}Exact McNemar p = ${fmt(d.p_value, 5)}.`;
  return `${caution}${decision}${stats(a)}<div class="grid">${tradeoffs()}${caseMap(a)}</div>${systemsTable()}${note("Reading the evidence", interval + " Related cases can make this evidence look more precise than it is.")}`;
}
