function historyView() {
  const h = payload.history,
    windows = h.windows,
    idx = state.window,
    w = windows[idx],
    m = w.metrics;
  const ref = windows[0],
    shift = w.shifts[0];
  $("#mode").textContent = "Monitoring report";
  $("#heading").innerHTML =
    `<div><div class="identity"><h1>${esc(h.system)}</h1>${w.alerts.length ? badge(`${w.alerts.length} alerts`, "warn", "warning") : badge("Within limits", "good", "check")}</div>
 <div class="subline">${windows.length} windows <i class="dot"></i> Reference ${esc(ref.version)} <i class="dot"></i> ${esc(when(w.timestamp))}</div></div><select id="window" aria-label="Current window">${windows.map((win, i) => option(i, `${i + 1} · ${win.version}`, idx)).join("")}</select>`;
  $("#tabs").hidden = true;
  $("#hash").innerHTML = hashShort(w.run_id);
  const W = 530,
    H = 208,
    B = H - 35,
    L = 43,
    R = W - 25,
    T = 19;
  const X = (i) => L + (i / (windows.length - 1)) * (R - L),
    Y = (y) => B - y * (B - T);
  const axis = Array.from(
    { length: 5 },
    (_, i) =>
      `<line class="gridline" x1="${L}" x2="${R}" y1="${Y(i / 4)}" y2="${Y(i / 4)}"/><text x="${L - 6}" y="${Y(i / 4) + 4}" text-anchor="end">${i * 25}%</text>`,
  ).join("");
  const line = windows.map((entry, i) => `${X(i)},${Y(entry.metrics.rate)}`).join(" ");
  const threshold = ref.metrics.rate - h.max_drop;
  const trend = `<section class="card pad">${title("Pass rate by window", "Dashed line marks the minimum rate vs the reference")}
 <div class="chart-box"><svg class="chart" viewBox="0 0 ${W} ${H}" role="group" aria-label="Pass rate over time">${axis}
 ${threshold >= 0 ? `<path d="M ${L} ${Y(threshold)} H${R}" stroke="#c95a65" stroke-dasharray="4 4"/>` : ""}
 <polyline points="${line}" fill="none" stroke="#5545ce" stroke-width="2.5"/>
 ${windows
   .map(
     (
       entry,
       i,
     ) => `<g class="point" data-window="${i}" role="button" tabindex="0" aria-label="Window ${i + 1}"><title>${esc(entry.version)} · ${pct(entry.metrics.rate)}</title>
 <circle cx="${X(i)}" cy="${Y(entry.metrics.rate)}" r="${i === idx ? 8 : 5}" class="marker" fill="${entry.alerts.length ? "#d94e5f" : "#5146d3"}" stroke="white" stroke-width="2"/>
 ${windows.length < 14 || i === idx ? `<text x="${X(i)}" y="${B + 22}" text-anchor="middle">${i + 1}</text>` : ""}</g>`,
   )
   .join("")}</svg></div></section>`;
  const distribution = sec(
    title("Distribution shifts", `Window ${idx + 1} · largest bin change per dimension`),
    table(
      ["Dimension", "#TV distance", "Largest change", "#Reference", "#Current"],
      w.shifts
        .map(
          (
            s,
          ) => `<tr><td>${esc(s.dimension)}</td><td class="numeric">${s.distance > h.max_shift ? badge(fmt(s.distance, 4), "warn") : fmt(s.distance, 4)}</td>
 <td>${esc(s.bin ?? "Missing")}</td><td class="numeric">${pct(s.reference)}</td><td class="numeric">${pct(s.current)}</td></tr>`,
        )
        .join(""),
      "Distribution shifts",
    ),
    `Total variation runs from 0 (same mix) to 1 (disjoint). Alert above ${fmt(h.max_shift)}.`,
  );
  const list = sec(
    title("Observation windows", "Select a row to inspect its distribution"),
    table(
      [
        "Window",
        "Version",
        "Revision",
        "#Cases",
        "#Pass rate",
        "#Change",
        "#Critical",
        "#Errors",
        "Status",
      ],
      windows
        .map(
          (
            e,
            i,
          ) => `<tr class="${idx === i ? "current" : ""}" data-window="${i}"><td><button>${i + 1}${i === 0 ? " · Reference" : ""}</button></td>
 <td>${esc(e.version)}</td><td>${esc(e.revision)}</td><td class="numeric">${e.metrics.cases}</td><td class="numeric">${pct(e.metrics.rate)}</td>
 <td class="numeric">${sign(e.pass_delta, pp(e.pass_delta))}</td><td class="numeric">${e.metrics.critical}</td><td class="numeric">${e.metrics.errors}</td><td>${e.alerts.length ? badge("Alert", "warn") : badge("Clear", "good")}</td></tr>`,
        )
        .join(""),
      "Observation windows",
    ),
  );
  return `<div class="stats">${stat("Pass rate", pct(m.rate), `${m.passed} / ${m.cases} cases`)}
 ${stat("Change", sign(w.pass_delta, pp(w.pass_delta)), `Limit −${fmt(h.max_drop * 100)} pp`, "groups")}
 ${stat("Largest shift", fmt(shift.distance, 4), esc(shift.dimension), "layers")}${stat("Critical failures", m.critical, m.errors + " execution errors", "warning")}</div>
 ${w.alerts.length ? note("Review this window", w.alerts.join(" "), true) : ""}
 <div class="grid">${trend}${distribution}</div>${list}<section class="card pad stack">${items(h.warnings)}</section>`;
}
