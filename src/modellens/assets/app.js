function draw() {
  if (run) heading();
  const views = {
    overview,
    cases: explorer,
    policy: policyView,
    groups: () => classView() + groupView(),
    details: detailsView,
  };
  $("#content").innerHTML = run ? views[state.tab]() : historyView();
}
function resetFilters() {
  state.query = "";
  state.filter = "all";
  state.group = null;
  state.pair = null;
  state.page = 0;
}
function selectSystem(name) {
  if (!name || name === base || !names.includes(name)) return;
  state.target = name;
  resetFilters();
  draw();
}
function gotoTab(name) {
  state.tab = name;
  draw();
  window.scrollTo(0, 0);
}
$("#export").innerHTML = icon("down") + "Export JSON";
$("#export").addEventListener("click", () => {
  download(
    run ? "summary.json" : "history.json",
    JSON.stringify(report || payload.history, null, 2) + "\n",
  );
});
document.addEventListener("change", (e) => {
  const v = e.target.value;
  switch (e.target.id) {
    case "target":
      selectSystem(v);
      break;
    case "axis":
      state.metric = v;
      draw();
      break;
    case "filter":
      state.filter = v;
      state.page = 0;
      $("#rows").innerHTML = caseList();
      break;
    case "attempt":
      showCase(state.caseIndex, Number(v));
      break;
    case "window":
      state.window = Number(v);
      draw();
      break;
  }
});
document.addEventListener("input", (e) => {
  const param = e.target.dataset.param;
  if (param && Object.hasOwn(assumptions, param)) {
    if (e.target.validity.valid) assumptions[param] = e.target.valueAsNumber;
    $("#workload").innerHTML = document.querySelector(".planner input:invalid")
      ? '<p class="note" role="alert">Enter a value within the indicated range in each field.</p>'
      : workloadTable();
  }
  if (e.target.id === "search") {
    state.query = e.target.value;
    state.page = 0;
    $("#rows").innerHTML = caseList();
  }
});
document.addEventListener("click", (e) => {
  const t =
    e.target.closest(
      "[data-tab],[data-window],[data-pick],[data-case],[data-filter],[data-next],[data-page],[data-slice]",
    ) || e.target.closest("button");
  if (!t || t.disabled) return;
  const d = t.dataset;
  if (d.tab) {
    resetFilters();
    gotoTab(d.tab);
  } else if (d.pick) selectSystem(d.pick);
  else if (d.filter) {
    resetFilters();
    state.filter = d.filter;
    gotoTab("cases");
  } else if ("case" in d) showCase(Number(d.case));
  else if ("next" in d) showCase(Number(d.next));
  else if ("page" in d) {
    state.page += Number(d.page);
    $("#rows").innerHTML = caseList();
    window.scrollTo(0, 0);
  } else if ("confusion" in d) {
    resetFilters();
    state.pair = d.confusion.split(",").map(Number);
    gotoTab("cases");
  } else if ("slice" in d) {
    resetFilters();
    state.group = assessment(state.target).slices[Number(d.slice)];
    gotoTab("cases");
  } else if ("window" in d) {
    state.window = Number(d.window);
    draw();
  } else if (t.id === "policy-export")
    download("policy.json", JSON.stringify(policy, null, 2) + "\n");
  else if (t.id === "export-cases")
    download(
      "cases.jsonl",
      filtered()
        .map(({ c }) => JSON.stringify(c) + "\n")
        .join(""),
      "application/x-ndjson",
    );
  else if (t.id === "close") $("#detail").close();
  else if (t.id === "ungroup") {
    state.group = null;
    state.pair = null;
    state.page = 0;
    draw();
  } else if (t.id === "reset") {
    resetFilters();
    draw();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("g[role=button]") && (e.key === " " || e.key === "Enter")) {
    e.preventDefault();
    e.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  }
  if (!$("#detail").open || e.target.matches("select,input")) return;
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
    e.preventDefault();
    $("#detail").querySelectorAll("[data-next]")[e.key === "ArrowRight" ? 1 : 0].click();
  }
});
const narrowView = window.matchMedia("(max-width: 600px)");
narrowView.addEventListener("change", () => {
  if (run && state.tab === "overview" && !$("#detail").open) draw();
});
if (run) {
  document.title = run.suite.name + " · Model Lens";
  $("#version").textContent = run.lens_version;
  $("#hash").innerHTML = "Run " + hashShort(report.run_id);
}
draw();
