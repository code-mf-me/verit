"""Render the canonical AST back to surface s-expression text (a projection)."""
from __future__ import annotations

import json


def render_expr(x: dict) -> str:
    k = x["kind"]
    if k == "num":
        return str(x["value"])
    if k == "float":
        return str(x["value"])
    if k == "bool":
        return "true" if x["value"] else "false"
    if k == "str":
        return json.dumps(x["value"])
    if k == "var":
        return x["name"]
    if k == "binop":
        if "rhs" in x:
            return f'({x["op"]} {render_expr(x["lhs"])} {render_expr(x["rhs"])})'
        return f'(not {render_expr(x["lhs"])})'
    if k == "begin":
        return "(begin " + " ".join(render_expr(e) for e in x["body"]) + ")"
    if k == "if":
        return f'(if {render_expr(x["cond"])} {render_expr(x["then"])} {render_expr(x["otherwise"])})'
    if k == "cond":
        parts = []
        for test, body in x["clauses"]:
            if test["kind"] == "bool" and test["value"] is True:
                head = "else"
            else:
                head = render_expr(test)
            parts.append(f'({head} {render_expr(body)})')
        return "(cond " + " ".join(parts) + ")"
    if k == "match":
        parts = []
        for pat, body in x["clauses"]:
            head = "else" if pat is None else render_expr(pat)
            parts.append(f'({head} {render_expr(body)})')
        return "(match " + render_expr(x["expr"]) + " " + " ".join(parts) + ")"
    if k == "let":
        return f'(let {x["name"]} {render_expr(x["value"])} {render_expr(x["body"])})'
    if k == "list":
        return "(list " + " ".join(render_expr(e) for e in x["items"]) + ")"
    if k == "map":
        parts = []
        for kk, vv in x["pairs"]:
            parts.append(render_expr(kk))
            parts.append(render_expr(vv))
        return "(map " + " ".join(parts) + ")"
    if k == "app":
        inner = " ".join(render_expr(a) for a in x["args"])
        return f'({x["fn"]} {inner})' if inner else f'({x["fn"]})'
    if k == "for":
        return f'(for {x["var"]} {render_expr(x["list"])} {render_expr(x["body"])})'
    if k == "fold":
        return f'(fold {x["var"]} {render_expr(x["init"])} {render_expr(x["list"])} {render_expr(x["body"])})'
    if k == "try":
        return f'(try {render_expr(x["body"])} (catch {x["catch"]} {render_expr(x["handler"])})'
    raise ValueError(f"bad node kind {k!r}")


def render_program(fn: dict) -> str:
    parts = [f'(def {fn["name"]} ({" ".join(fn["params"])})']
    if fn.get("returns", "int") != "int":
        parts.append(f'  (returns {fn["returns"]})')
    if fn["requires"]:
        parts.append("  (requires " + " ".join(render_expr(r) for r in fn["requires"]) + ")")
    if fn["ensures"]:
        parts.append("  (ensures " + " ".join(render_expr(e) for e in fn["ensures"]) + ")")
    parts.extend("  " + render_expr(e) for e in fn["body"])
    return "\n".join(parts) + ")\n"
