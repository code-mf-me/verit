"""Static checker: validates the canonical AST and infers simple types.

Types: "int", "bool", "string". User functions are int-valued (v1);
strings flow through literals, effects and string builtins. Emits
structured VeritErrors (code + node id + prose).
"""
from __future__ import annotations

from .errors import VeritError

_EFFECT_SIG = {
    "print": (["string"], "int"),
    "readLine": ([], "string"),
    "readFile": (["string"], "string"),
    "writeFile": (["string", "string"], "int"),
    "len": (["any"], "int"),
    "size": (["string"], "int"),
    "at": (["any", "int"], "string"),
    "str": (["int"], "string"),
    "substr": (["string", "int", "int"], "string"),
    "indexOf": (["string", "string"], "int"),
    "startsWith": (["string", "string"], "bool"),
    "split": (["string", "string"], "string"),
    "join": (["string", "string"], "string"),
    "charCodeAt": (["string", "int"], "int"),
    "fromCharCode": (["int"], "string"),
    "exec": (["string"], "int"),
    "printErr": (["string"], "int"),
    "replace": (["string", "string", "string"], "string"),
    "mapGet": (["map", "string"], "string"),
    "listPush": (["list", "string"], "list"),
    "listSet": (["list", "int", "string"], "list"),
    "mapPut": (["map", "string", "string"], "map"),
    "jstr": (["string"], "string"),
    "jnum": (["string"], "int"),
    "jlen": (["string"], "int"),
    "jelem": (["string", "int"], "string"),
    "jquote": (["string"], "string"),
    "argCount": ([], "int"),
    "arg": (["int"], "string"),
    "abs": (["int"], "int"),
    "min": (["int", "int"], "int"),
    "max": (["int", "int"], "int"),
    "gcd": (["int", "int"], "int"),
    "pow": (["int", "int"], "int"),
    "trim": (["string"], "string"),
    "toUpper": (["string"], "string"),
    "toLower": (["string"], "string"),
    "contains": (["string", "string"], "bool"),
    "parseInt": (["string"], "int"),
    "parseFloat": (["string"], "float"),
    "floor": (["float"], "float"),
    "ceil": (["float"], "float"),
    "round": (["float"], "float"),
    "sqrt": (["float"], "float"),
    "listMap": (["string", "list"], "list"),
    "listFilter": (["string", "list"], "list"),
}

_ARITH = {"+", "-", "*", "/", "%"}

_NUMERIC = ("int", "float", "any")

_BITWISE = {"&", "|", "^", "<<", ">>"}


def _arith_type(lt: str, rt: str | None) -> str:
    if "float" in (lt, rt):
        return "float"
    return "int"


def _compat(want: str, got: str) -> bool:
    """list/map are string-compatible (JSON text at runtime); int promotes to float."""
    if want == got or want == "any" or got == "any":
        return True
    if want == "float" and got == "int":
        return True
    return {want, got} <= {"string", "list", "map"}


def infer_param_types(module: list[dict]) -> dict[str, list[str]]:
    """One-pass unification: infer each parameter's type from call sites.

    Params start as "any"; constraints from application arguments refine them.
    Unresolved params default to "int". Raises VeritError on conflicts.
    """
    fns = {f["name"]: f for f in module}
    types = {f["name"]: ["any"] * len(f["params"]) for f in module}

    def typeof(x: dict, env: dict[str, str]) -> str:
        k = x["kind"]
        if k == "num":
            return "int"
        if k == "float":
            return "float"
        if k == "bool":
            return "bool"
        if k == "str":
            return "string"
        if k == "var":
            return env.get(x["name"], "any")
        if k == "binop":
            op = x["op"]
            lt = typeof(x["lhs"], env)
            rt = typeof(x["rhs"], env) if "rhs" in x else None
            if op == "+" and (lt == "string" or rt == "string"):
                return "string"
            if op in _ARITH:
                return _arith_type(lt, rt)
            if op in _BITWISE or op == "~":
                return "int"
            return "bool"
        if k == "if":
            typeof(x["cond"], env)
            tt = typeof(x["then"], env)
            typeof(x["otherwise"], env)
            return tt
        if k == "cond":
            t = "int"
            for test, body in x["clauses"]:
                typeof(test, env)
                t = typeof(body, env)
            return t
        if k == "match":
            typeof(x["expr"], env)
            t = "int"
            for pat, body in x["clauses"]:
                if pat is not None:
                    typeof(pat, env)
                t = typeof(body, env)
            return t
        if k == "let":
            vt = typeof(x["value"], env)
            return typeof(x["body"], {**env, x["name"]: vt})
        if k == "begin":
            t = "int"
            for e in x["body"]:
                t = typeof(e, env)
            return t
        if k == "list":
            for e in x["items"]:
                typeof(e, env)
            return "list"
        if k == "map":
            for pair in x["pairs"]:
                typeof(pair[0], env)
                typeof(pair[1], env)
            return "map"
        if k == "app":
            name = x["fn"]
            atypes = [typeof(a, env) for a in x["args"]]
            if name in fns:
                pt = types[name]
                for i, at in enumerate(atypes):
                    if i < len(pt) and at != "any":
                        if pt[i] == "any":
                            pt[i] = at
                        elif not _compat(pt[i], at):
                            raise VeritError("TYPE_MISMATCH", f"{name} param {i} used as {pt[i]} and {at}")
                        elif pt[i] != at:
                            pt[i] = "string"
                return fns[name].get("returns", "int")
            if name == "str":
                return "string"
            return _EFFECT_SIG.get(name, ([], "any"))[1]
        if k == "for":
            typeof(x["list"], env)
            return typeof(x["body"], {**env, x["var"]: "string"})
        if k == "fold":
            it = typeof(x["init"], env)
            return typeof(x["body"], {**env, x["var"]: "string", "acc": it})
        if k == "try":
            typeof(x["body"], env)
            return typeof(x["handler"], {**env, x["catch"]: "string"})
        return "any"

    for _ in range(16):
        changed = False
        for f in module:
            env = dict(zip(f["params"], types[f["name"]]))
            for e in f["body"]:
                before = [list(v) for v in types.values()]
                typeof(e, env)
                if before != list(types.values()):
                    changed = True
        if not changed:
            break
    return {n: [t if t != "any" else "int" for t in ts] for n, ts in types.items()}


class Checker:
    def __init__(self, module: list[dict]):
        self.module = module
        self.fns = {f["name"]: f for f in module}
        self.errors: list[VeritError] = []
        self.param_types = infer_param_types(module)

    def check(self) -> list[dict]:
        names = set()
        for f in self.module:
            if f["name"] in names:
                self._err("DUP_FN", f"duplicate function '{f['name']}'", f["id"])
            names.add(f["name"])
            if f["name"] == "main" and f["params"]:
                self._err("BAD_MAIN", "main must take no parameters", f["id"])
        for f in self.module:
            self.check_fn(f)
        return [e.to_dict() for e in self.errors]

    def check_fn(self, fn: dict) -> None:
        self.env: dict[str, str] = dict(zip(fn["params"], self.param_types.get(fn["name"], ["int"] * len(fn["params"]))))
        self.cur = fn
        for req in fn["requires"]:
            t = self.type_of(req)
            if t not in ("bool", "any"):
                self._err("TYPE_MISMATCH", f"requires must be bool, got {t}", req.get("id"))
        ret_type = "int"
        for e in fn["body"]:
            ret_type = self.type_of(e)
        declared = fn.get("returns", "int")
        if declared != "any" and not _compat(declared, ret_type):
            self._err("TYPE_MISMATCH", f"{fn['name']} declared returns {declared} but body is {ret_type}", fn["id"])
        self.env["ret"] = ret_type
        for ens in fn["ensures"]:
            t = self.type_of(ens)
            if t not in ("bool", "any"):
                self._err("TYPE_MISMATCH", f"ensures must be bool, got {t}", ens.get("id"))

    def _err(self, code: str, msg: str, node: str | None) -> None:
        self.errors.append(VeritError(code, msg, node=node))

    def type_of(self, x: dict) -> str:
        k = x["kind"]
        if k == "num":
            return "int"
        if k == "float":
            return "float"
        if k == "bool":
            return "bool"
        if k == "str":
            return "string"
        if k == "var":
            name = x["name"]
            if name not in self.env:
                self._err("UNBOUND_VAR", f"unknown identifier '{name}'", x.get("id"))
                return "any"
            return self.env[name]
        if k == "binop":
            op = x["op"]
            lt = self.type_of(x["lhs"])
            rt = self.type_of(x["rhs"]) if "rhs" in x else None
            if op in _ARITH:
                if op == "+" and (lt == "string" or rt == "string"):
                    if lt not in ("string", "any") or rt not in ("string", "any"):
                        self._err("TYPE_MISMATCH", f"+ needs two strings or two numbers, got {lt}, {rt}", x.get("id"))
                        return "any"
                    return "string"
                if op == "%" and ("float" in (lt, rt)):
                    self._err("TYPE_MISMATCH", f"'%' needs ints, got {lt}, {rt}", x.get("id"))
                    return "any"
                if lt not in _NUMERIC or rt not in _NUMERIC:
                    self._err("TYPE_MISMATCH", f"'{op}' needs numbers, got {lt}, {rt}", x.get("id"))
                    return "any"
                return _arith_type(lt, rt)
            if op in _BITWISE:
                if lt not in ("int", "any") or rt not in ("int", "any"):
                    self._err("TYPE_MISMATCH", f"'{op}' needs ints, got {lt}, {rt}", x.get("id"))
                    return "any"
                return "int"
            if op == "~":
                if lt not in ("int", "any"):
                    self._err("TYPE_MISMATCH", f"~ needs int, got {lt}", x.get("id"))
                return "int"
            if op in ("<", "<=", ">", ">="):
                if "string" in (lt, rt) or "list" in (lt, rt) or "map" in (lt, rt):
                    if lt not in ("string", "any") or rt not in ("string", "any"):
                        self._err("TYPE_MISMATCH", f"'{op}' needs two strings, got {lt}, {rt}", x.get("id"))
                elif lt not in _NUMERIC or rt not in _NUMERIC:
                    self._err("TYPE_MISMATCH", f"'{op}' needs numbers, got {lt}, {rt}", x.get("id"))
                return "bool"
            if op in ("=", "!="):
                if lt in ("list", "map"):
                    lt = "string"
                if rt in ("list", "map"):
                    rt = "string"
                if lt in _NUMERIC and rt in _NUMERIC:
                    return "bool"
                if lt != rt and "any" not in (lt, rt):
                    self._err("TYPE_MISMATCH", f"'{op}' compares {lt} with {rt}", x.get("id"))
                return "bool"
            if op in ("and", "or"):
                if lt not in ("bool", "any") or rt not in ("bool", "any"):
                    self._err("TYPE_MISMATCH", f"'{op}' needs bools, got {lt}, {rt}", x.get("id"))
                return "bool"
            if op == "not":
                if lt not in ("bool", "any"):
                    self._err("TYPE_MISMATCH", f"not needs bool, got {lt}", x.get("id"))
                return "bool"
            self._err("BAD_OP", f"unknown operator '{op}'", x.get("id"))
            return "any"
        if k == "begin":
            t = "int"
            for e in x["body"]:
                t = self.type_of(e)
            return t
        if k == "if":
            ct = self.type_of(x["cond"])
            if ct not in ("bool", "any"):
                self._err("TYPE_MISMATCH", f"if condition must be bool, got {ct}", x["cond"].get("id"))
            tt = self.type_of(x["then"])
            et = self.type_of(x["otherwise"])
            if _compat(tt, et):
                return tt if et == "any" else et
            self._err("TYPE_MISMATCH", f"if branches differ: {tt} vs {et}", x.get("id"))
            return "any"
        if k == "cond":
            t = None
            for test, body in x["clauses"]:
                ct = self.type_of(test)
                if ct not in ("bool", "any"):
                    self._err("TYPE_MISMATCH", f"cond test must be bool, got {ct}", test.get("id"))
                bt = self.type_of(body)
                if t is None:
                    t = bt
                elif _compat(t, bt):
                    t = t if bt == "any" else bt
                else:
                    self._err("TYPE_MISMATCH", f"cond branches differ: {t} vs {bt}", x.get("id"))
                    return "any"
            return t if t is not None else "int"
        if k == "match":
            et = self.type_of(x["expr"])
            t = None
            for pat, body in x["clauses"]:
                if pat is not None:
                    pt = self.type_of(pat)
                    if et not in ("any",) and pt not in ("any",) and pt != et:
                        self._err("TYPE_MISMATCH", f"match pattern type {pt} != expr type {et}", pat.get("id"))
                bt = self.type_of(body)
                if t is None:
                    t = bt
                elif _compat(t, bt):
                    t = t if bt == "any" else bt
                else:
                    self._err("TYPE_MISMATCH", f"match branches differ: {t} vs {bt}", x.get("id"))
                    return "any"
            return t if t is not None else "int"
        if k == "let":
            vt = self.type_of(x["value"])
            saved = self.env
            self.env = dict(self.env)
            self.env[x["name"]] = vt
            bt = self.type_of(x["body"])
            self.env = saved
            return bt
        if k == "list":
            for e in x["items"]:
                self.type_of(e)
            return "list"
        if k == "map":
            for pair in x["pairs"]:
                kt = self.type_of(pair[0])
                if kt not in ("string", "any"):
                    self._err("TYPE_MISMATCH", f"map key must be string, got {kt}", pair[0].get("id"))
                self.type_of(pair[1])
            return "map"
        if k == "app":
            fname = x["fn"]
            args = [self.type_of(a) for a in x["args"]]
            if fname in self.fns:
                f = self.fns[fname]
                if len(args) != len(f["params"]):
                    self._err("ARITY", f"{fname} expects {len(f['params'])} args, got {len(args)}", x.get("id"))
                else:
                    for want, got in zip(self.param_types.get(fname, []), args):
                        if not _compat(want, got):
                            self._err("TYPE_MISMATCH", f"{fname} arg must be {want}, got {got}", x.get("id"))
                return f.get("returns", "int")
            if fname == "str":
                if len(args) != 1:
                    self._err("ARITY", f"str expects 1 arg, got {len(args)}", x.get("id"))
                elif args[0] not in ("int", "float", "any"):
                    self._err("TYPE_MISMATCH", f"str arg must be int or float, got {args[0]}", x.get("id"))
                return "string"
            if fname in _EFFECT_SIG:
                sig, ret = _EFFECT_SIG[fname]
                if len(args) != len(sig):
                    self._err("ARITY", f"{fname} expects {len(sig)} args, got {len(args)}", x.get("id"))
                else:
                    for want, got in zip(sig, args):
                        if not _compat(want, got):
                            self._err("TYPE_MISMATCH", f"{fname} arg must be {want}, got {got}", x.get("id"))
                return ret
            self._err("UNKNOWN_FN", f"call to unknown function '{fname}'", x.get("id"))
            return "any"
        if k == "for":
            lt = self.type_of(x["list"])
            if lt not in ("list", "map", "any"):
                self._err("TYPE_MISMATCH", f"for needs a list, got {lt}", x.get("id"))
            saved = self.env
            self.env = dict(self.env)
            self.env[x["var"]] = "string"
            bt = self.type_of(x["body"])
            self.env = saved
            return bt
        if k == "fold":
            it = self.type_of(x["init"])
            saved = self.env
            self.env = dict(self.env)
            self.env[x["var"]] = "string"
            self.env["acc"] = it
            bt = self.type_of(x["body"])
            self.env = saved
            if not _compat(it, bt):
                self._err("TYPE_MISMATCH", f"fold init is {it} but body is {bt}", x.get("id"))
                return "any"
            return it
        if k == "try":
            bt = self.type_of(x["body"])
            saved = self.env
            self.env = dict(self.env)
            self.env[x["catch"]] = "string"
            ht = self.type_of(x["handler"])
            self.env = saved
            if not _compat(bt, ht):
                self._err("TYPE_MISMATCH", f"try body is {bt} but handler is {ht}", x.get("id"))
                return "any"
            return ht if bt == "any" else bt
        self._err("BAD_NODE", f"cannot check node kind {k!r}", x.get("id"))
        return "any"


def check_program(fn: dict) -> list[dict]:
    return Checker([fn]).check()


def check_module(module: list[dict]) -> list[dict]:
    return Checker(module).check()
