"""Small, standalone evidence files. No scripts or external resources."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

TITLES = {
    "blocked": "Baseline blocked",
    "review": "Review the surviving changes",
    "incomplete": "Partial verification",
    "caught": "Selected changes caught",
    "plan": "Ready to test",
}
LABELS = {
    "gap": "Test improvement verified",
    "survived": "Survived",
    "caught": "Caught",
    "inconclusive": "Inconclusive",
}
STYLES = """
*{box-sizing:border-box}body{margin:0;background:#f5f6f4;color:#142b30;font:16px/1.52 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:950px;margin:auto;padding:38px 5%}header{display:flex;justify-content:space-between;gap:16px;font-size:.8rem;letter-spacing:.1em;font-weight:700}
b{color:#106252}header strong:before{content:'◉';color:#087b64;margin-right:10px}
h1{font-size:clamp(1.9rem,5vw,2.9rem);letter-spacing:-.045em;line-height:1.1;margin:42px 0 12px}
h2{font-size:1.2rem;margin:30px 0 14px}p{margin:.6rem 0;color:#42585c}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;margin:28px 0;background:#3b5558;border-radius:12px;overflow:hidden}
.stats div{background:#163538;color:#cedfde;font-size:.84rem;padding:18px}.stats strong{display:block;font-size:1.85rem;color:white}
article,aside{padding:20px;margin:14px 0;border:1px solid #d7e1de;border-radius:12px;background:white}
article strong{display:block;margin-top:13px;font-size:1.15rem}
span{display:inline-block;font-size:.76rem;font-weight:700;border-radius:5px;padding:4px 9px;background:#e7edee}
.gap,.survived{color:#94420f;background:#ffebd8}.caught{background:#ddf3e8;color:#166149}
pre,code{font: .87rem/1.6 ui-monospace,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}pre{background:#f2f6f4;padding:14px;border-radius:6px}
a{color:#086953;font-weight:600}summary{cursor:pointer;color:#35585b}details{margin-top:14px}
small{display:block;color:#537074;margin-top:8px}footer{border-top:1px solid #cfd9d5;margin:26px 0;padding-top:15px}
@media(max-width:580px){.stats{grid-template-columns:1fr 1fr}main{padding:22px 4%}}
"""


def report(r: dict[str, Any], patches: dict[str, str]) -> str:
    def e(x: Any) -> str:
        return escape(str(x))

    rows = r.get("findings", [])
    missed = sum(r["status"] in {"gap", "survived"} for r in rows)
    title = TITLES[r["status"]]
    if missed:
        title = f"Tests missed {missed} simulated change" + ("s" if missed != 1 else "")
    counts = [
        (r.get("passed", 0), "Baseline passes"),
        (len(rows), "Changes tried"),
        (sum(x["status"] == "caught" for x in rows), "Caught"),
        (len(patches), "Verified patches"),
    ]
    cards = ""
    for row in sorted(rows, key=lambda x: list(LABELS).index(x["status"])):
        state = row["status"]
        cards += f'<article><span class="{state}">{LABELS[state]}</span><small>{e(row["file"])} · line {row["line"]}</small><strong>{e(row["reason"])}</strong><pre>- {e(row["before"])}\n+ {e(row["after"])}</pre>'
        if "patch" in row:
            origin = {
                "supplied": "Proposed test file",
                "appended": "Proposed test using local helpers",
                "boundary": "Generated boundary test",
                "observed": "Assertion based on a test value",
            }.get(row.get("origin", ""), "Test improvement")
            name = row["patch"]
            proof = row["proof"]
            replay = (
                f" · Restored copy · {proof['restored_passed']} passed"
                if "restored_passed" in proof
                else ""
            )
            cards += f'<p>The existing tests missed this change. The new assertion failed on the altered copy at line {proof["line"]}.</p><small>{origin} · Original code with patch · {proof["original_passed"]} passed{replay}</small><small>{e(proof["node"])}</small><pre>+ {e(row["assertion"])}</pre><p>Confirm the observed value matches your requirements before applying.</p><a href="{name}" download>Save test patch</a><details><summary>Inspect patch</summary><pre>{e(patches[name])}</pre></details>'
        elif state == "survived":
            cards += "<p>The focused tests still passed. Check whether this change matters for a real input. It may be equivalent for these tests.</p>"
            if row.get("proposal"):
                cards += f"<p>{e(row['proposal'])}</p>"
        elif state == "caught":
            cards += "<p>An assertion failed in the altered copy.</p>"
            for test, line in row.get("caught_by", {}).items():
                cards += f"<small>{e(test)} · line {e(line)}</small>"
        else:
            cards += f"<p>{e(row['error'])}</p>"
        cards += (
            "<details><summary>Focused tests</summary><pre>"
            + e("\n".join(row["tests"]))
            + "</pre></details></article>"
        )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model Lens · {e(r["project"])}</title><style>{STYLES}</style><main>
<header><strong>MODEL LENS</strong>{e(r["project"])}</header>
<h1>{title}</h1><p>{e(r["scope"])} · {e(r["created"])}</p>
<section class="stats">{"".join(f"<div><strong>{v}</strong>{k}</div>" for v, k in counts)}</section>
<p>{e(r.get("error", "Each trial changes one expression in a fresh copy. Results cover only the indicated tests and changes."))}</p>
<h2>Evidence</h2>{cards}
<aside><b>Scope and limits</b><p>{r["candidates"]} candidates · {r.get("unreached", "Unknown")} unreached · {len(r.get("skipped", []))} skipped or expected failures · {r.get("runs", 0)} {e(r.get("runner", "pytest"))} runs</p>
<p>{e("Time budget reached. " if r.get("budget_exhausted") else "")}A surviving change is a prompt for review. A caught change does not establish overall correctness.</p>
<details open><summary>Test selection and exclusions</summary><pre>{e(chr(10).join(r["tests"] + r.get("failed", []) + r.get("skipped", [])))}</pre>
<p>First unreached locations</p><pre>{e(chr(10).join(r.get("unreached_examples", [])) or "—")}</pre></details></aside>
<footer><a href="audit.json">Machine-readable results</a><small>Snapshot SHA-256 · {r["snapshot"]}</small></footer></main></html>"""


def write(out: Path, r: dict[str, Any], patches: dict[str, str]) -> None:
    out.mkdir(parents=True, exist_ok=False)
    for name, body in patches.items():
        (out / name).write_bytes(body.encode())
    (out / "audit.json").write_bytes((json.dumps(r, indent=2, ensure_ascii=False) + "\n").encode())
    (out / "report.html").write_bytes(report(r, patches).encode())
