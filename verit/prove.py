"""Optional symbolic contract checking via Z3 (`verit prove`).

Translates the canonical AST into SMT-LIB (int/bool fragment) and asks,
for every def: "does there exist an input satisfying `requires` for which
`ensures` fails?"
- unsat            -> PROVEN
- sat              -> COUNTEREXAMPLE (structured result with model)
- recursive defs, effects, floats, strings, loops -> SKIPPED
  (runtime contract checks still apply to those)

If z3 is not installed, prove_module raises VeritError("NO_Z3") and the
caller can fall back to runtime checks.
"""
from __future__ import annotations

from typing import Any

from .errors import VeritError

try:
    import z3  # type: ignore
    HAVE_Z3 = True
except ImportError:  # pragma: no cover - environment dependent
    z3 = None
    HAVE_Z3 = False


class _Unsupported(Exception):
    pass


def _tdiv(a, b):
    """C-style truncating division (verit `/`); b == 0 maps to 0 (runtime raises DIV_ZERO)."""
    # z3 Int division floors; truncation equals floor when a*b >= 0, else floor + 1.
    return z3.If(b == 0, z3.IntVal(0), z3.If(a * b >= 0, a / b, a / b + 1))


def _tmod(a, b):
    """C-style remainder (verit `%`)."""
    return a - _tdiv(a, b) * b


def _to_z3(e: dict, env: dict[str, Any], defs: dict[str, dict], stack: tuple) -> Any:
    k = e["kind"]
    if k == "num":
        return z3.IntVal(e["value"])
    if k == "bool":
        return z3.BoolVal(e["value"])
    if k == "var":
        if e["name"] not in env:
            raise _Unsupported(f"unknown var {e['name']}")
        return env[e["name"]]
    if k == "binop":
        op = e["op"]
        if op == "and":
            return z3.And(_to_z3(e["lhs"], env, defs, stack), _to_z3(e["rhs"], env, defs, stack))
        if op == "or":
            return z3.Or(_to_z3(e["lhs"], env, defs, stack), _to_z3(e["rhs"], env, defs, stack))
        if op in ("not", "~"):
            return z3.Not(_to_z3(e["lhs"], env, defs, stack))
        l = _to_z3(e["lhs"], env, defs, stack)
        r = _to_z3(e["rhs"], env, defs, stack)
        if op == "+":
            return l + r
        if op == "-":
            return l - r
        if op == "*":
            return l * r
        if op == "/":
            return _tdiv(l, r)
        if op == "%":
            return _tmod(l, r)
        if op == "<":
            return l < r
        if op == "<=":
            return l <= r
        if op == ">":
            return l > r
        if op == ">=":
            return l >= r
        if op == "=":
            return l == r
        if op == "!=":
            return l != r
        if op == "&":
            return l & r
        if op == "|":
            return l | r
        if op == "^":
            return l ^ r
        raise _Unsupported(f"unsupported op {op}")
    if k == "if":
        return z3.If(_to_z3(e["cond"], env, defs, stack),
                     _to_z3(e["then"], env, defs, stack),
                     _to_z3(e["otherwise"], env, defs, stack))
    if k == "let":
        v = _to_z3(e["value"], env, defs, stack)
        env2 = dict(env)
        env2[e["name"]] = v
        return _to_z3(e["body"], env2, defs, stack)
    if k == "app":
        fn = e["fn"]
        args = [_to_z3(a, env, defs, stack) for a in e["args"]]
        if fn == "abs" and len(args) == 1:
            return z3.If(args[0] >= 0, args[0], -args[0])
        if fn == "min" and len(args) == 2:
            return z3.If(args[0] < args[1], args[0], args[1])
        if fn == "max" and len(args) == 2:
            return z3.If(args[0] > args[1], args[0], args[1])
        if fn in defs:
            if fn in stack:
                raise _Unsupported(f"recursive call {fn}")
            callee = defs[fn]
            if callee.get("returns") not in ("int", "bool"):
                raise _Unsupported(f"callee {fn} returns {callee.get('returns')}")
            cenv = dict(env)
            for p, a in zip(callee["params"], args):
                cenv[p] = a
            return _to_z3(_body_value(callee), cenv, defs, stack + (fn,))
        raise _Unsupported(f"unsupported call {fn}")
    raise _Unsupported(f"unsupported node kind {k}")


def _body_value(fn: dict) -> dict:
    body = fn["body"]
    if len(body) == 1:
        return body[0]
    # non-final exprs must be print effects; final expr is the return value
    for e in body[:-1]:
        if not (e["kind"] == "app" and e["fn"] in ("print", "printErr")):
            raise _Unsupported("non-final non-effect expr")
    return body[-1]


def _callees(fn: dict) -> set[str]:
    """Names of user defs called anywhere in fn's body/contracts."""
    names: set[str] = set()

    def walk(x):
        if not isinstance(x, dict):
            return
        if x.get("kind") == "app" and isinstance(x.get("fn"), str):
            names.add(x["fn"])
        for v in x.values():
            if isinstance(v, dict):
                walk(v)
            elif isinstance(v, list):
                for i in v:
                    walk(i)

    for e in fn["body"]:
        walk(e)
    for e in fn.get("requires", []) + fn.get("ensures", []):
        walk(e)
    return names


def _in_cycle(name: str, defs: dict[str, dict]) -> bool:
    """True if `name` can reach itself through user-def calls."""
    seen: set[str] = set()
    stack = [name]
    while stack:
        cur = stack.pop()
        if cur == name and seen:
            return True
        if cur in seen or cur not in defs:
            continue
        seen.add(cur)
        stack.extend(_callees(defs[cur]))
    return False


def prove_module(forms: list[dict]) -> list[dict]:
    """Returns one result dict per def: {name, status, detail?}."""
    if not HAVE_Z3:
        raise VeritError("NO_Z3", "z3-solver is not installed; symbolic proving unavailable (runtime checks still apply)")
    defs = {f["name"]: f for f in forms if f.get("kind") == "fun"}
    results = []
    for f in forms:
        if f.get("kind") != "fun":
            continue
        name = f["name"]
        if f.get("returns") not in ("int", "bool"):
            results.append({"name": name, "status": "skipped", "detail": f"returns {f.get('returns')}"})
            continue
        if _in_cycle(name, defs):
            results.append({"name": name, "status": "skipped", "detail": "recursive (runtime checks apply)"})
            continue
        params = f["params"]
        env: dict[str, Any] = {p: z3.Int(p) for p in params}
        ret = z3.Int("ret") if f.get("returns") == "int" else z3.Bool("ret")
        env["ret"] = ret
        try:
            reqs = [_to_z3(r, env, defs, (name,)) for r in f.get("requires", [])]
            body = _to_z3(_body_value(f), env, defs, (name,))
            ens = [_to_z3(e, env, defs, (name,)) for e in f.get("ensures", [])]
        except _Unsupported as u:
            results.append({"name": name, "status": "skipped", "detail": str(u)})
            continue
        s = z3.Solver()
        s.set("timeout", 10000)
        for r in reqs:
            s.add(r)
        s.add(ret == body)
        if not ens:
            results.append({"name": name, "status": "proven", "detail": "no ensures"})
            continue
        s.add(z3.Not(z3.And(*ens)))
        res = s.check()
        if res == z3.unsat:
            results.append({"name": name, "status": "proven"})
        elif res == z3.sat:
            m = s.model()
            cex = {}
            for p in params:
                v = m[env[p]]
                if v is not None:
                    cex[p] = v.as_long() if z3.is_int_value(v) else str(v)
            results.append({"name": name, "status": "counterexample", "detail": cex})
        else:
            results.append({"name": name, "status": "skipped", "detail": "solver timeout/unknown"})
    return results
