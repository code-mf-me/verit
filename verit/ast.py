"""Canonical typed AST for Verit.

The canonical store is JSON-serializable dicts with deterministic node ids.
Surface s-expression text is only a rendered projection of this AST.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

OPS = {"+", "-", "*", "/", "%", "<", "<=", ">", ">=", "=", "!=", "&", "|", "^", "<<", ">>"}
LOGIC_OPS = {"and", "or", "not", "~"}
EFFECTS = {"print", "readLine", "readFile", "writeFile"}


def _id(kind: str, payload: str) -> str:
    return "n-" + hashlib.sha1(f"{kind}:{payload}".encode()).hexdigest()[:12]


def num(value: int, id: str | None = None) -> dict:
    return {"kind": "num", "value": value, "id": id or _id("num", str(value))}


def float_(text: str, id: str | None = None) -> dict:
    return {"kind": "float", "value": text, "id": id or _id("float", text)}


def boolean(value: bool, id: str | None = None) -> dict:
    return {"kind": "bool", "value": value, "id": id or _id("bool", str(value))}


def string(value: str, id: str | None = None) -> dict:
    return {"kind": "str", "value": value, "id": id or _id("str", value)}


def var(name: str, id: str | None = None) -> dict:
    return {"kind": "var", "name": name, "id": id or _id("var", name)}


def binop(op: str, lhs: dict, rhs: dict | None = None) -> dict:
    node: dict[str, Any] = {"kind": "binop", "op": op, "lhs": lhs, "id": _id("binop", op + json.dumps(lhs, sort_keys=True))}
    if rhs is not None:
        node["rhs"] = rhs
        node["id"] = _id("binop", op + json.dumps([lhs, rhs], sort_keys=True))
    return node


def iff(cond: dict, then: dict, otherwise: dict) -> dict:
    return {"kind": "if", "cond": cond, "then": then, "otherwise": otherwise,
            "id": _id("if", json.dumps([cond, then, otherwise], sort_keys=True))}


def cond(clauses: list[list[dict]]) -> dict:
    return {"kind": "cond", "clauses": [[t, b] for t, b in clauses],
            "id": _id("cond", json.dumps(clauses, sort_keys=True))}


def match(expr: dict, clauses: list[list[dict | None, dict]]) -> dict:
    return {"kind": "match", "expr": expr, "clauses": [[pat, b] for pat, b in clauses],
            "id": _id("match", json.dumps([expr, [[p, b] for p, b in clauses]], sort_keys=True, default=str))}


def match(expr: dict, clauses: list[list[dict | None, dict]]) -> dict:
    return {"kind": "match", "expr": expr, "clauses": [[pat, b] for pat, b in clauses],
            "id": _id("match", json.dumps([expr, [[p, b] for p, b in clauses]], sort_keys=True, default=str))}


def let(name: str, value: dict, body: dict) -> dict:
    return {"kind": "let", "name": name, "value": value, "body": body,
            "id": _id("let", name + json.dumps([value, body], sort_keys=True))}


def begin(body: list[dict]) -> dict:
    return {"kind": "begin", "body": body, "id": _id("begin", json.dumps(body, sort_keys=True))}


def list_(items: list[dict]) -> dict:
    return {"kind": "list", "items": items,
            "id": _id("list", json.dumps(items, sort_keys=True))}


def map_(pairs: list[tuple[dict, dict]]) -> dict:
    return {"kind": "map", "pairs": [[k, v] for k, v in pairs],
            "id": _id("map", json.dumps(pairs, sort_keys=True))}


def for_(var: str, list_e: dict, body: dict) -> dict:
    return {"kind": "for", "var": var, "list": list_e, "body": body,
            "id": _id("for", var + json.dumps([list_e, body], sort_keys=True))}


def fold(var: str, init: dict, list_e: dict, body: dict) -> dict:
    return {"kind": "fold", "var": var, "init": init, "list": list_e, "body": body,
            "id": _id("fold", var + json.dumps([init, list_e, body], sort_keys=True))}


def try_(body: dict, catch: str, handler: dict) -> dict:
    return {"kind": "try", "body": body, "catch": catch, "handler": handler,
            "id": _id("try", catch + json.dumps([body, handler], sort_keys=True))}


def app(fn: str, args: list[dict]) -> dict:
    return {"kind": "app", "fn": fn, "args": args,
            "id": _id("app", fn + json.dumps(args, sort_keys=True))}


def fun(name: str, params: list[str], requires: list[dict], ensures: list[dict], body: list[dict],
        returns: str = "int") -> dict:
    return {"kind": "fun", "name": name, "params": params, "returns": returns,
            "requires": requires, "ensures": ensures, "body": body,
            "id": _id("fun", name + ",".join(params))}


def strip_ids(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: strip_ids(v) for k, v in node.items() if k != "id"}
    if isinstance(node, list):
        return [strip_ids(v) for v in node]
    return node


def to_json(node: dict) -> str:
    return json.dumps(strip_ids(node), indent=2, sort_keys=True)
