"""Recheck real test proposals, including redundant, conflicting and stale evidence."""

import json
import shutil
import subprocess

import pytest

from modellens.audit import confirm, plan
from modellens.audit.cli import EXAMPLE, TYPESCRIPT_EXAMPLE
from modellens.cli import main


def checkout(tmp_path, files):
    repo = tmp_path / "store"
    repo.mkdir()
    subprocess.check_call(["git", "init", "-q"], cwd=repo)
    for name, body in files.items():
        (repo / name).write_bytes(body)
    return repo


def test_combined_and_redundant(tmp_path, capsys):
    files = {
        "orders.py": b"""def order(r):
    return dict(sold=r.get("sold"), left=r.get("left"), returned=r.get("returned"))
""",
        "test_orders.py": b"""from orders import order

def test_quantity():
    receipt=order(dict(sold=2, left=4, returned=1))
    assert receipt['sold']==2
""",
        "test_returns.py": b"""from orders import order

def test_return():
    assert order({'returned':1})['returned']==1
""",
    }
    repo = checkout(tmp_path, files)
    out = tmp_path / "audit"
    assert main(["audit", str(repo), "--deep", "--test", "test_orders.py", "-o", str(out)]) == 0
    args = ["confirm", str(out), "--repo", str(repo)]
    limited = tmp_path / "focused"
    assert main([*args, "--plan", "--all"]) == 0
    assert main([*args, "-o", str(limited)]) == 0
    report = json.loads((limited / "confirmation.json").read_bytes())
    assert report["before"] == report["after"] == 1
    assert report["verified"] == 2
    assert {r["failures"]["test_orders.py::test_quantity"] for r in report["findings"]} == {6, 7}
    subprocess.check_call(["git", "apply", "--check", str(limited / "tests.patch")], cwd=repo)
    expanded = tmp_path / "expanded"
    capsys.readouterr()
    assert main([*args, "--all", "--json", "-o", str(expanded)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["before"] == result["restored"] == 2 and result["verified"] == 1
    assert {r["status"] for r in result["findings"]} == {"covered", "verified"}
    additions = [
        s for s in (expanded / "tests.patch").read_text().splitlines() if s.startswith("+ ")
    ]
    assert additions == ["+    assert receipt['left'] == 4"]
    assert plan.files(repo) == files


def test_reject_stale_and_modified(tmp_path):
    repo = checkout(tmp_path, EXAMPLE)
    out = tmp_path / "original"
    assert main(["audit", str(repo), "-o", str(out)]) == 0
    args = ["confirm", str(out), "--repo", str(repo), "--plan"]
    assert main(args) == 0
    assert main([*args, "--test", "test_orders.py::test_refund"]) == 2
    patch = out / "test-01.patch"
    patch.write_bytes(patch.read_bytes() + b"unverified")
    assert main(args) == 2
    info = json.loads((out / "audit.json").read_bytes())
    row = next(x for x in info["findings"] if x["status"] == "gap")
    del row["patch_sha256"]
    with pytest.raises(ValueError, match="Patch does not match"):
        confirm.read_case(out, EXAMPLE, row, False)
    with pytest.raises(ValueError, match="relative test"):
        confirm.read_case(out, EXAMPLE, row | {"proof": {"node": "../test_orders.py::test"}}, False)
    with pytest.raises(ValueError, match="reference"):
        confirm.read_case(out, EXAMPLE, row | {"patch": "../test-01.patch"}, False)
    with pytest.raises(ValueError, match="Ambiguous"):
        confirm.read_case(out, EXAMPLE, row | {"start": 999}, False)
    (repo / "orders.py").write_bytes(b"# later\n")
    with pytest.raises(ValueError, match="checkout has changed"):
        confirm.load([out], plan.files(repo))


def test_preexisting_coverage_and_blocker(tmp_path):
    files = EXAMPLE | {
        "test_other.py": b"""from orders import receipt

def test_other():
    assert receipt({"refunded": 2})["refunded"] == 2
""",
        "test_error.py": b"def test_fail(): assert False\n",
    }
    repo = checkout(tmp_path, files)
    out = tmp_path / "original"
    assert main(["audit", str(repo), "--test", "test_orders.py", "-o", str(out)]) == 0
    args = ["confirm", str(out), "--repo", str(repo)]
    covered = tmp_path / "covered"
    assert (
        main([*args, "--test", "test_orders.py", "--test", "test_other.py", "-o", str(covered)])
        == 0
    )
    assert json.loads((covered / "confirmation.json").read_bytes())["status"] == "covered"
    assert not (covered / "tests.patch").exists()
    bad = tmp_path / "bad"
    assert main([*args, "--all", "-o", str(bad)]) == 2
    assert not (bad / "tests.patch").exists()
    assert json.loads((bad / "confirmation.json").read_bytes())["status"] == "blocked"
    assert main([*args, "--test", "test_other.py", "--plan"]) == 2


def test_node_new_file(tmp_path):
    node = shutil.which("node")
    if (
        not node
        or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 24
    ):
        pytest.skip("needs Node 24+")
    repo = checkout(tmp_path, TYPESCRIPT_EXAMPLE)
    out = tmp_path / "original"
    assert main(["audit", str(repo), "-o", str(out)]) == 0
    result = tmp_path / "verified"
    assert (
        main(["confirm", str(out), str(out), "--repo", str(repo), "--all", "-o", str(result)]) == 0
    )
    info = json.loads((result / "confirmation.json").read_bytes())
    assert info["before"] == 1 and info["restored"] == 2 and info["verified"] == 1
    subprocess.check_call(["git", "apply", "--check", str(result / "tests.patch")], cwd=repo)
    assert plan.files(repo) == TYPESCRIPT_EXAMPLE
