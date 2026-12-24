"""Syntax-aware changes and test candidates for JavaScript and erasable TypeScript."""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from .plan import JS, Change, test_file

OPS = {
    "<": "<=",
    ">": ">=",
    "<=": "<",
    ">=": ">",
    "===": "!==",
    "!==": "===",
    "==": "!=",
    "!=": "==",
    "&&": "||",
    "||": "&&",
    "+": "-",
    "-": "+",
    "*": "+",
    "??": "||",
}
TS = (".ts", ".cts", ".mts")


def parse(path: str, source: bytes) -> Node:
    grammar = (
        tree_sitter_typescript.language_typescript()
        if path.endswith(TS)
        else tree_sitter_javascript.language()
    )
    root = Parser(Language(grammar)).parse(source).root_node
    if root.has_error:
        raise SyntaxError(f"Unsupported syntax in {path}")
    return root


def walk(root: Node) -> Iterator[Node]:
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in {
            "type_annotation",
            "interface_declaration",
            "type_alias_declaration",
            "literal_type",
            "enum_declaration",
            "type_arguments",
            "comment",
        }:
            continue
        yield n
        stack.extend(reversed(n.named_children))


def value(n: Node | None) -> str:
    return (n.text or b"").decode() if n else ""


def changes(path: str, source: bytes, lines: set[int] | None) -> list[Change]:
    root = parse(path, source)
    result = []
    for n in walk(root):
        field = ""
        if n.type == "binary_expression":
            op = n.child_by_field_name("operator")
            if op is None or value(op) not in OPS:
                continue
            token = op
            old = value(op)
            new = OPS[old]
            rank = 2 if old[0] in "<>" else 4
            reason = "Shift the boundary" if rank == 2 else "Change the operator"
        elif (
            n.type in {"true", "false", "number"}
            and n.parent
            and n.parent.type == "pair"
            and n.parent.child_by_field_name("value") == n
        ):
            token = n
            field = value(n.parent.child_by_field_name("key")).strip("'\"")
            if not field.isidentifier() or len(field) > 45:
                continue
            old = value(n)
            if n.type == "number":
                if not re.fullmatch(r"[0-9]{1,7}", old):
                    continue
                new = "1" if old == "0" else "0"
            else:
                new = "true" if old == "false" else "false"
            reason = f"Change the {field} value"
            rank = 1
        elif (
            n.type == "member_expression"
            and n.parent
            and n.parent.type == "pair"
            and n.parent.child_by_field_name("value") == n
            and re.fullmatch(r"[a-zA-Z_]\w*\.length", value(n))
        ):
            field = value(n.parent.child_by_field_name("key")).strip("'\"")
            if not field.isidentifier():
                continue
            token = n
            old = value(n)
            new = old + " + 1"
            rank, reason = 1, f"Overcount {field} by one"
        elif n.type == "unary_expression" and value(n.child_by_field_name("operator")) == "!":
            token = n.children[0]
            old, new, rank, reason = "!", "", 5, "Remove negation"
        elif n.type == "update_expression" and n.parent and n.parent.type == "expression_statement":
            target = n.child_by_field_name("argument")
            operator = n.child_by_field_name("operator")
            if not target or target.type != "member_expression" or not operator:
                continue
            token = operator
            field = value(target.child_by_field_name("property"))
            old = value(token)
            new = "--" if old == "++" else "++"
            rank, reason = 3, f"Reverse the {field} update"
        elif n.type == "augmented_assignment_expression" and value(
            n.child_by_field_name("operator")
        ) in {"+=", "-="}:
            operator = n.child_by_field_name("operator")
            assert operator is not None
            token = operator
            old = value(token)
            new = "-=" if old == "+=" else "+="
            rank, reason = 3, "Reverse the update"
            field = value(n.child_by_field_name("left")).split(".")[-1]
        else:
            continue
        line = token.start_point.row + 1
        if lines is not None and line not in lines:
            continue
        result.append(
            Change(path, line, token.start_byte, token.end_byte, old, new, reason, int(rank), field)
        )
    return result


def tests(
    data: dict[str, bytes], targets: set[str], requested: list[str], changed: set[str]
) -> list[str]:
    if requested:
        specs = []
        for item in requested:
            path = Path(item.replace("\\", "/")).as_posix()
            if path in data:
                specs.append(path)
                continue
            directory, pattern = posixpath.split(path)
            matches = [
                p
                for p in data
                if posixpath.dirname(p) == directory
                and p.endswith(JS)
                and test_file(p)
                and fnmatchcase(posixpath.basename(p), pattern)
            ]
            if not matches:
                raise ValueError(f"No matching Node test files for {item}")
            specs.extend(sorted(matches))
        if any(p not in data or not p.endswith(JS) or p.startswith("-") for p in specs):
            raise ValueError("Choose existing Node test files relative to the Git root")
        return list(dict.fromkeys(specs))
    scores = []
    for p, b in data.items():
        if not p.endswith(JS) or not test_file(p) or not re.search(rb"""['"]node:test['"]""", b):
            continue
        score = 100 if p in changed else 0
        for target in targets:
            rel = posixpath.relpath(target, posixpath.dirname(p) or ".")
            if not rel.startswith("."):
                rel = "./" + rel
            if rel.encode() in b:
                score += 6
            if Path(p).stem.split(".")[0].endswith(Path(target).stem):
                score += 3
        scores.append((-score, p))
    return [p for s, p in sorted(scores) if s < 0 or len(scores) <= 3][:4]


@dataclass(frozen=True)
class Site:
    file: str
    name: str
    end: int
    line: int
    indent: str
    terminator: str


def sites(data: dict[str, bytes], tests: list[str]) -> dict[str, Site]:
    points: dict[str, Site] = {}
    for p in tests:
        raw = data[p]
        if not re.search(
            rb"""\bassert\s*(?:from|=\s*require\()\s*['"](?:node:)?assert(?:/strict)?['"]""", raw
        ):
            continue
        for n in walk(parse(p, raw)):
            if (
                n.type != "lexical_declaration"
                or value(n.children[0]) != "const"
                or not n.parent
                or n.parent.type != "statement_block"
            ):
                continue
            callback = n.parent.parent
            args = callback.parent if callback else None
            call = args.parent if args else None
            if (
                not call
                or call.type != "call_expression"
                or value(call.child_by_field_name("function")) not in {"it", "test"}
            ):
                continue
            var = n.named_children[0]
            name = value(var.child_by_field_name("name"))
            if not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,39}", name) or re.search(
                "token|secret|passw|key|nonce|email|pin|phone", name, re.I
            ):
                continue
            indent = raw[raw.rfind(b"\n", 0, n.start_byte) + 1 : n.start_byte].decode()
            if indent.strip():
                continue
            end = raw.find(b"\n", n.end_byte)
            if end < 0 or raw[n.end_byte : end].strip():
                continue
            points[str(len(points))] = Site(
                p,
                name,
                end + 1,
                n.end_point.row + 2,
                indent,
                ";" if raw[n.end_byte - 1 : n.end_byte] == b";" else "",
            )
            if len(points) >= 160:
                return points
    return points


def insert(source: bytes, site: Site, line: str) -> bytes:
    nl = b"\r\n" if b"\r\n" in source else b"\n"
    return source[: site.end] + (site.indent + line).encode() + nl + source[site.end :]


def instrument(data: dict[str, bytes], points: dict[str, Site]) -> dict[str, bytes]:
    copy = data.copy()
    for key, point in reversed(points.items()):
        copy[point.file] = insert(
            copy[point.file], point, f'globalThis.__modelLensObserve("{key}", {point.name});'
        )
    return copy


def boundary(data: dict[str, bytes], change: Change) -> tuple[str, bytes] | None:
    """Only call an exported, single-expression predicate with one literal threshold."""
    if change.original not in {"<", ">", "<=", ">="} or change.file.endswith((".cjs", ".cts")):
        return None
    for stmt in parse(change.file, data[change.file]).named_children:
        if stmt.type != "export_statement" or value(stmt).startswith("export default"):
            continue
        fn = stmt.child_by_field_name("declaration")
        if not fn:
            continue
        if fn.type == "lexical_declaration":
            decl = fn.named_children[0]
            name = value(decl.child_by_field_name("name"))
            fn = decl.child_by_field_name("value")
        else:
            name = value(fn.child_by_field_name("name"))
        if (
            not fn
            or fn.type not in {"arrow_function", "function_declaration"}
            or not name.isidentifier()
            or value(fn).startswith("async")
        ):
            continue
        param = fn.child_by_field_name("parameters") or fn.child_by_field_name("parameter")
        body = fn.child_by_field_name("body")
        if not param or not body:
            continue
        if body.type == "statement_block":
            if (
                len(body.named_children) != 1
                or body.named_children[0].type != "return_statement"
                or not body.named_children[0].named_children
            ):
                continue
            body = body.named_children[0].named_children[0]
        expected = json.dumps(change.original.endswith("="))
        if body.type == "ternary_expression":
            truth = body.child_by_field_name("consequence")
            other = body.child_by_field_name("alternative")
            test_expr = body.child_by_field_name("condition")
            if not test_expr or not all(
                re.fullmatch(r"true|false|null|[0-9]{1,8}", value(item)) for item in (truth, other)
            ):
                continue
            expected = value(truth if change.original.endswith("=") else other)
            body = test_expr
        if body.type != "binary_expression":
            continue
        op = body.child_by_field_name("operator")
        left = value(body.child_by_field_name("left"))
        limit = value(body.child_by_field_name("right"))
        if (
            not op
            or op.start_byte != change.start
            or not left.isidentifier()
            or not re.fullmatch(r"-?\d{1,8}", limit)
        ):
            continue
        if not re.fullmatch(
            r"\s*" + re.escape(left) + r"\s*(?::\s*number\s*)?", value(param).strip("()")
        ):
            continue
        # The caller computes the path relative to the test directory.
        test = f"""import {{ test }} from 'node:test'
import assert from 'node:assert/strict'
import {{ {name} }} from __LENS_MODULE__

test('{name} at the exact threshold', () => {{
  assert.strictEqual({name}({limit}), {expected})
}})
"""
        return f"lens-{name}-{limit}.test.mjs", test.encode()
    return None
