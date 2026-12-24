"""Use real Node coverage and assertion events, including native TypeScript."""

import json
import shutil
import subprocess

import pytest

from modellens.audit import javascript as js
from modellens.audit import node, plan
from modellens.audit.cli import TYPESCRIPT_EXAMPLE
from modellens.cli import main

NODE = shutil.which("node")
supported = (
    NODE and int(subprocess.check_output([NODE, "-p", "process.versions.node.split('.')[0]"])) >= 24
)
requires_node = pytest.mark.skipif(not supported, reason="requires Node 24+")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "space #checkout"
    root.mkdir()
    subprocess.check_call(["git", "init", "-q"], cwd=root)
    for path, data in TYPESCRIPT_EXAMPLE.items():
        (root / path).write_bytes(data)
    return root


def test_plan_and_mixed_scope(repo, capsys):
    args = ["audit", str(repo), "--plan", "--json"]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["runner"] == "node:test"
    assert result["tests"] == ["qualify.test.mts"]
    assert result["candidates"] == 1
    assert main([*args, "--test", "*.test.mts"]) == 0
    assert json.loads(capsys.readouterr().out)["tests"] == ["qualify.test.mts"]
    with pytest.raises(ValueError, match="No matching"):
        js.tests(plan.files(repo), set(), ["*.test.mts", "absent/*.test.ts"], set())
    (repo / "code.py").write_text("x = True")
    (repo / "test_code.py").write_text("def test_code(): pass")
    assert main(args) == 2
    assert main([*args, "--engine", "node"]) == 0
    assert main([*args, "--node", "no-such-file"]) == 2
    assert main([*args, "--engine", "node", "--test", "test_code.py"]) == 2
    assert not plan.source("foo.d.ts")
    assert not plan.source("foo.min.js")
    assert not js.tests({"a.test.js": b"// Jest"}, set(), [], set())
    (repo / "qualify.mts").write_text("export const x = (")
    assert main([*args, "--engine", "node"]) == 2


@requires_node
def test_native_ts_boundary_round_trip(repo, tmp_path):
    out = tmp_path / "verified"
    args = ["audit", str(repo), "--ci", "-o"]
    assert main([*args, str(out)]) == 1
    row = json.loads((out / "audit.json").read_bytes())["findings"][0]
    assert row["origin"] == "boundary"
    assert row["proof"]["original_passed"] == row["proof"]["restored_passed"] == 2
    assert plan.files(repo) == TYPESCRIPT_EXAMPLE
    subprocess.check_call(["git", "apply", str(out / row["patch"])], cwd=repo)
    assert main([*args, str(tmp_path / "after"), "--no-patches"]) == 0


@requires_node
@pytest.mark.parametrize("ext", ["js", "ts", "cjs", "cts"])
def test_nested_values(tmp_path, ext):
    cjs = ext.startswith("c")
    path, test = f"view.{ext}", f"tests/view.test.{ext}"
    imports = (
        f"""const assert = require('node:assert/strict')
const {{test}} = require('node:test')
const {{view}} = require('../{path}')
"""
        if cjs
        else f"""import assert from 'node:assert/strict'
import {{ test }} from 'node:test'
import {{ view }} from '../{path}'
"""
    )
    prefix = "exports.view = " if cjs else "export const view = "
    data = {
        path: (
            prefix
            + """() => ({list:[{count:1, get trap(){throw Error('getter')}}]})
"""
        ).encode(),
        test: (
            imports
            + """test('recap', () => {
  const received = view()
  assert.equal(received.list.length,1)
})"""
        ).encode(),
        "package.json": b'{"type":"module"}',
    }
    changes = js.changes(path, data[path], None)
    result, patches = node.audit(data, NODE, changes, [test], 1, 20, 40, 1)
    row = result["findings"][0]
    assert row["status"] == "gap"
    assert "received.list[0].count, 1" in row["assertion"]
    assert row["proof"]["line"] == 6
    (tmp_path / "tests").mkdir()
    (tmp_path / test).write_bytes(data[test])
    patch = tmp_path / "fix.patch"
    patch.write_bytes(patches[row["patch"]].encode())
    subprocess.check_call(["git", "apply", "--check", str(patch)], cwd=tmp_path)


@requires_node
def test_extra_and_inconclusive(repo, tmp_path):
    path = tmp_path / "edge.test.mjs"
    path.write_text("""import {test} from 'node:test'
import assert from 'node:assert/strict'
import {qualifies} from '../qualify.mts'
test('edge',()=>assert.equal(qualifies(10),true))
""")
    args = ["audit", str(repo), "--ci", "-o"]
    out = tmp_path / "supplied"
    assert main([*args, str(out), "--extra-test", str(path)]) == 1
    row = json.loads((out / "audit.json").read_bytes())["findings"][0]
    assert row["origin"] == "supplied"
    (repo / "qualify.test.mts").write_text("""import {test} from 'node:test'
import {qualifies} from './qualify.mts'
test('throws',()=>{if(!qualifies(10))throw Error('no')})
test.skip('later',()=>{})
""")
    out = tmp_path / "incomplete"
    assert main([*args, str(out)]) == 2
    report = json.loads((out / "audit.json").read_bytes())
    assert len(report["skipped"]) == 1
    assert report["findings"][0]["status"] == "inconclusive"
    (repo / "qualify.test.mts").write_text("import 'node:test'; import 'missing-package'")
    out = tmp_path / "broken"
    assert main([*args, str(out)]) == 2
    assert json.loads((out / "audit.json").read_bytes())["status"] == "blocked"


def test_syntax_guards_and_priority():
    path = "price.ts"
    source = """type C = { enabled: true }
const café = "x > 1"
export const price = (n: number) => n >= 9 ? 3 : 2
const box = {ok: true, n: items.length, bad: 1.2}
count /* math */ += 1
const x = !flag
""".encode()
    options = js.changes(path, source, None)
    assert [o.line for o in options] == [3, 4, 4, 5, 6]
    assert b"price(9), 3" in js.boundary({path: source}, options[0])[1]
    assert b"items.length + 1" in options[2].edit(source)
    assert b"-= 1" in options[3].edit(source)
    assert b"x = flag" in options[4].edit(source)
    assert js.changes(path, source, {1, 2}) == []
    assert node.audit({}, "", [], [], 1, 1, 0, 1)[0]["budget_exhausted"]
    assert (
        node.classify({"ids": []}, {"ids": ["x"], "hit": {path: [3]}}, options[0]) == "inconclusive"
    )


@requires_node
def test_append_using_local_helpers(repo, tmp_path):
    (repo / "qualify.mts").write_text("export const add=(out:{count:number}) => { out.count++ }\n")
    (repo / "qualify.test.mts").write_text("""import { test } from 'node:test'
import assert from 'node:assert/strict'
import { add } from './qualify.mts'
function scenario() {
  const out = {count: 1}
  add(out)
  return out
}
test('record',()=>assert.ok(scenario()))
""")
    snippet = tmp_path / "snippet.ts"
    snippet.write_text("test('count',()=>assert.equal(scenario().count, 2))")
    out = tmp_path / "verified"
    args = ["audit", str(repo), "--append-test", str(snippet), "--ci", "-o"]
    assert main([*args, str(out)]) == 1
    row = json.loads((out / "audit.json").read_bytes())["findings"][0]
    assert row["origin"] == "appended" and row["proof"]["restored_passed"] == 2
    subprocess.check_call(["git", "apply", "--check", str(out / row["patch"])], cwd=repo)
    snippet.write_text("test('incorrect',()=>assert.equal(scenario().count, 0))")
    out = tmp_path / "rejected"
    assert main([*args, str(out)]) == 1
    assert not list(out.glob("*.patch"))
    assert main([*args, str(tmp_path / "disabled"), "--no-patches"]) == 2


@requires_node
def test_example_and_no_patches(tmp_path, repo):
    assert (
        main(["try", "--engine", "node", "--node", NODE, "--ci", "-o", str(tmp_path / "example")])
        == 1
    )
    assert main(["audit", str(repo), "--no-patches", "--ci", "-o", str(tmp_path / "no")]) == 1
    assert not list((tmp_path / "no").glob("*.patch"))


def test_ignore_unsafe_candidates_and_values():
    for source in [
        "export default function x(n){return n>2}",
        "export async function x(n){return n>2}",
        "export function x(n){log(n);return n>2}",
        "export const x=n=>n>2?fn():4",
        "export const x=(n,k)=>n>2",
        "export function x(n){return n>limit}",
    ]:
        data = {"x.js": source.encode()}
        change = js.changes("x.js", data["x.js"], None)[0]
        assert not js.boundary(data, change)
    assert not js.sites({"x.test.js": b"test('x',()=>{})"}, ["x.test.js"])
    data = {
        "x.test.js": b"""import assert from 'node:assert/strict'
function helper(){
  const res = 2
}
test('safe',()=>{
  const secret = 123
  const token = 56
  const left = 1; const right = 2
})
"""
    }
    assert not js.sites(data, list(data))
    assert not js.changes("x.js", b"let i=0; i++; const obj={'not simple':false};", None)


def test_runner_failures(monkeypatch):
    def timeout(*args):
        raise TimeoutError("timed out")

    monkeypatch.setattr(node, "execute", timeout)
    assert node.trial(TYPESCRIPT_EXAMPLE, "node", [], [], 1)["error"] == "timed out"
    monkeypatch.setattr(node, "execute", lambda *args: (1, ""))
    assert "Node 24" in node.trial(TYPESCRIPT_EXAMPLE, "node", [], [], 1)["error"]
