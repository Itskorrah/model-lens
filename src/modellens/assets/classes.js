function classifyAttempt(trial) {
  const cfg = run.suite.classification;
  let value = trial.prediction?.output;
  for (const token of cfg.path.split("/").slice(1)) {
    const key = token.replace(/~1/g, "/").replace(/~0/g, "~");
    if (!value || typeof value !== "object" || !Object.hasOwn(value, key)) return cfg.labels.length;
    value = value[key];
  }
  const index = cfg.labels.indexOf(value);
  return index < 0 ? cfg.labels.length : index;
}
function classView() {
  const model = assessment(state.target).classification;
  if (!model) return "";
  const { counts, classes, labels, positive, groups } = model;
  const headers = ["Actual ↓ / Predicted →", ...[...labels, "Unclassified"].map((s) => "#" + s)];
  const rows = counts
    .map(
      (row, i) =>
        `<tr><td><strong>${esc(labels[i])}</strong></td>${row
          .map((n, j) => {
            const desc = `${labels[i]} predicted as ${labels[j] ?? "unclassified"} · ${n} attempts`;
            return `<td class="numeric">${n ? `<button class="option ${i === j ? "match" : "miss"}" aria-label="${esc(desc)}" data-confusion="${i},${j}">${n}</button>` : "<span class='muted'>0</span>"}</td>`;
          })
          .join("")}</tr>`,
    )
    .join("");
  const head = title(
    "Confusion matrix",
    "Select any non-zero count to see matching cases.",
    badge(`${pct(model.accuracy)} label accuracy`, "selected"),
  );
  const tableRows = classes
    .map(
      (c) =>
        `<tr><td>${esc(c.label)}</td><td class="numeric">${c.support}</td><td class="numeric">${c.predicted}</td><td class="numeric">${pct(c.precision)}</td><td class="numeric">${pct(c.recall)}</td><td class="numeric">${fmt(c.f1, 3)}</td></tr>`,
    )
    .join("");
  const errors = groups.length
    ? sec(
        title(
          `Group errors · ${positive} vs rest`,
          "One row per group, using attempt-level decisions.",
        ),
        table(
          [
            "Field",
            "Group",
            "#Attempts",
            "#Positives",
            "#Selection rate",
            "#Recall",
            "#False positive rate",
            "#Unclassified",
          ],
          groups
            .map(
              (g) =>
                `<tr><td>${esc(g.field)}</td><td>${esc(g.value ?? "Missing")}</td><td class="numeric">${g.attempts}</td><td class="numeric">${g.positives}</td><td class="numeric">${pct(g.selection_rate)}</td><td class="numeric">${pct(g.recall)}</td><td class="numeric">${pct(g.false_positive_rate)}</td><td class="numeric">${g.unknown}</td></tr>`,
            )
            .join(""),
          "Group error rates",
        ),
        "Check denominators before comparing. Undefined rates are blank. Unclassified predictions are treated as non-selections.",
      )
    : "";
  return (
    sec(
      head,
      table(headers, rows, "Confusion matrix"),
      "One observation per attempt. Label accuracy ignores the other checks in the evaluation contract.",
    ) +
    sec(
      title(
        "Class metrics",
        "Macro F1 requires observations in every declared class.",
        badge("Macro F1 · " + fmt(model.macro_f1, 3)),
      ),
      table(
        ["Label", "#Actual", "#Predicted", "#Precision", "#Recall", "#F1"],
        tableRows,
        "Class metrics",
      ),
    ) +
    errors
  );
}
