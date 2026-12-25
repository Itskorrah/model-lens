"""Small, standalone evidence files. No scripts or external resources."""

from __future__ import annotations

import base64
import hashlib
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


def download_url(body: str) -> str:
    # A file:// link may navigate to a text view instead of downloading.
    return "data:application/octet-stream;base64," + base64.b64encode(body.encode()).decode("ascii")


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
            cards += f'<p>The existing tests missed this change. The new assertion failed on the altered copy at line {proof["line"]}.</p><small>{origin} · Original code with patch · {proof["original_passed"]} passed{replay}</small><small>{e(proof["node"])}</small><pre>+ {e(row["assertion"])}</pre><p>Confirm the observed value matches your requirements before applying.</p><a href="{download_url(patches[name])}" download="{name}">Save test patch</a><details><summary>Inspect patch</summary><pre>{e(patches[name])}</pre></details>'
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
    for row in r.get("findings", []):
        if "patch" in row:
            row["patch_sha256"] = hashlib.sha256(patches[row["patch"]].encode()).hexdigest()
    for name, body in patches.items():
        (out / name).write_bytes(body.encode())
    (out / "audit.json").write_bytes((json.dumps(r, indent=2, ensure_ascii=False) + "\n").encode())
    (out / "report.html").write_bytes(report(r, patches).encode())


def comparison(r: dict[str, Any], patch: str) -> str:
    """Standalone report for the same changes before and after combining proposals."""

    def e(value: Any) -> str:
        return escape(str(value))

    proven = r["status"] == "verified"
    blocked = r["status"] == "blocked"
    title = (
        "Combined test patch verified"
        if proven
        else ("Confirmation stopped" if blocked else "Existing tests already caught these changes")
    )
    rows = r["findings"]
    old = sum(bool(row["previous_failures"]) for row in rows)
    stats = [
        ("Original tests passed", r.get("before", "—")),
        ("Patched tests passed", r.get("after", "—") if proven else "—"),
        ("Caught before", f"{old} / {len(rows)}" if not blocked else "—"),
        ("Caught with patch", f"{len(rows)} / {len(rows)}" if proven else "—"),
    ]
    cards = ""
    for row in rows:
        verified = proven and row["status"] == "verified"
        label = (
            "Missed before · caught with patch"
            if verified
            else ("Already caught · omitted" if row["previous_failures"] else "Unconfirmed")
        )
        cards += f'<article><span class="{"caught" if verified else "other"}">{label}</span><small>{e(row["file"])} · line {row["line"]}</small><strong>{e(row["reason"])}</strong><pre>- {e(row["before"])}\n+ {e(row["after"])}</pre>'
        if verified:
            origin = {
                "observed": "Generated assertion",
                "boundary": "Generated boundary test",
                "appended": "Supplied scenario",
                "supplied": "Supplied test file",
            }
            cards += f"<b>{origin.get(row['origin'], 'Test change')}</b><pre>+ {e(row['assertion'])}</pre>"
        for name, line in (row["previous_failures"] or row.get("failures", {})).items():
            cards += f"<small>{e(name)} · line {e(line)}</small>"
        cards += "</article>"
    action = (
        f'<p>After restoring the original code, {r.get("restored")} passed again. Confirm that the expected values match your requirements.</p><a href="{download_url(patch)}" download="tests.patch">Save combined test patch</a><details><summary>Inspect changes</summary><pre>{e(patch)}</pre></details>'
        if patch
        else f"<p>{e(r.get('error', 'The selected tests already cover these simulations. No patch needed.'))}</p>"
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Model Lens · {e(r["project"])}</title><style>{STYLES}</style><main>
<header><strong>MODEL LENS</strong>{e(r["project"])}</header><h1>{title}</h1>
<p>{len(r["tests"])} original test file{"s" if len(r["tests"]) != 1 else ""} · {e(r["runner"])} · {r["runs"]} runs · {e(r["created"])}</p>
<section class="stats">{"".join(f"<div><strong>{v}</strong>{k}</div>" for k, v in stats)}</section>
{action}<h2>Simulated changes</h2>{cards}
<aside><b>Scope</b><p>These results apply to the selected tests and simulated changes. A missed change alone does not establish a production defect.</p>
<details><summary>Original test files</summary><pre>{e(chr(10).join(r["tests"]))}</pre></details></aside>
<footer><a href="confirmation.json">Machine-readable results</a><small>Snapshot SHA-256 · {r["snapshot"]}</small></footer></main></html>"""
