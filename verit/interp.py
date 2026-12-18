"""Tree-walking interpreter with runtime contract checks.

Used by tests and as the reference semantics. The native binary enforces the
same contracts at run time (see codegen).
"""
from __future__ import annotations

import json
import subprocess
import sys
from typing import Any, TextIO

from .errors import VeritError


class RuntimeFailure(Exception):
    def __init__(self, error: VeritError):
        super().__init__(error.message)
        self.error = error


class Interp:
    def __init__(self, module: list[dict], stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout,
                 argv: list[str] | None = None):
        self.fns = {f["name"]: f for f in module}
        self.stdin = stdin
        self.stdout = stdout
        self.argv = list(sys.argv[1:] if argv is None else argv)

    def call(self, name: str, args: list[Any]) -> Any:
        fn = self.fns.get(name)
        if fn is None:
            raise RuntimeFailure(VeritError("UNKNOWN_FN", f"call to unknown function '{name}'"))
        params = fn["params"]
        if len(args) != len(params):
            raise RuntimeFailure(VeritError("ARITY", f"{name} expects {len(params)} args, got {len(args)}", node=fn.get("id")))
        env = dict(zip(params, args))
        for req in fn.get("requires", []):
            if not _truthy(self.eval_expr(req, env)):
                raise RuntimeFailure(VeritError("REQUIRES_FAIL", f"requires violated for inputs {args}", node=req.get("id"), detail={"inputs": [str(a) for a in args]}))
        ret = None
        for e in fn["body"]:
            ret = self.eval_expr(e, env)
        env["ret"] = ret
        for ens in fn.get("ensures", []):
            if not _truthy(self.eval_expr(ens, env)):
                raise RuntimeFailure(VeritError("ENSURES_FAIL", f"ensures violated for inputs {args}", node=ens.get("id"), detail={"inputs": [str(a) for a in args], "ret": str(ret)}))
        return ret

    def eval_expr(self, x: dict, env: dict[str, Any]) -> Any:
        k = x["kind"]
        if k == "num":
            return x["value"]
        if k == "float":
            return float(x["value"])
        if k == "bool":
            return x["value"]
        if k == "str":
            return x["value"]
        if k == "var":
            name = x["name"]
            if name not in env:
                raise RuntimeFailure(VeritError("UNBOUND_VAR", f"unknown identifier '{name}'", node=x.get("id")))
            return env[name]
        if k == "binop":
            return self._binop(x, env)
        if k == "begin":
            ret = None
            for e in x["body"]:
                ret = self.eval_expr(e, env)
            return ret
        if k == "if":
            c = self.eval_expr(x["cond"], env)
            if not isinstance(c, bool):
                raise RuntimeFailure(VeritError("TYPE_MISMATCH", "if condition must be bool", node=x["cond"].get("id")))
            return self.eval_expr(x["then"] if c else x["otherwise"], env)
        if k == "cond":
            for test, body in x["clauses"]:
                c = self.eval_expr(test, env)
                if not isinstance(c, bool):
                    raise RuntimeFailure(VeritError("TYPE_MISMATCH", "cond test must be bool", node=test.get("id")))
                if c:
                    return self.eval_expr(body, env)
            raise RuntimeFailure(VeritError("NO_MATCH", "cond: no clause matched", node=x.get("id")))
        if k == "let":
            v = self.eval_expr(x["value"], env)
            return self.eval_expr(x["body"], env | {x["name"]: v})
        if k == "list":
            return [self.eval_expr(e, env) for e in x["items"]]
        if k == "map":
            return {self.eval_expr(k, env): self.eval_expr(v, env) for k, v in x["pairs"]}
        if k == "for":
            lst = self.eval_expr(x["list"], env)
            if isinstance(lst, str):
                import json as _json
                lst = _json.loads(lst)
            ret = 0
            for e in lst:
                import json as _json
                ret = self.eval_expr(x["body"], env | {x["var"]: _json.dumps(e) if not isinstance(e, str) else _json.dumps(e)})
            return ret
        if k == "fold":
            import json as _json
            lst = self.eval_expr(x["list"], env)
            if isinstance(lst, str):
                lst = _json.loads(lst)
            acc = self.eval_expr(x["init"], env)
            for e in lst:
                acc = self.eval_expr(x["body"], env | {x["var"]: _json.dumps(e), "acc": acc})
            return acc
        if k == "try":
            try:
                return self.eval_expr(x["body"], env)
            except RuntimeFailure as e:
                return self.eval_expr(x["handler"], env | {x["catch"]: e.error.code})
        if k == "app":
            return self._app(x, env)
        raise RuntimeFailure(VeritError("BAD_NODE", f"cannot evaluate node kind {k!r}", node=x.get("id")))

    def _binop(self, x: dict, env: dict) -> Any:
        op = x["op"]
        if op == "and":
            return bool(self.eval_expr(x["lhs"], env)) and bool(self.eval_expr(x["rhs"], env))
        if op == "or":
            return bool(self.eval_expr(x["lhs"], env)) or bool(self.eval_expr(x["rhs"], env))
        if op == "not":
            return not self.eval_expr(x["lhs"], env)
        if op == "~":
            return ~self.eval_expr(x["lhs"], env)
        l = self.eval_expr(x["lhs"], env)
        r = self.eval_expr(x["rhs"], env)
        is_float = isinstance(l, float) or isinstance(r, float)
        if op == "+":
            return l + r
        if op == "-":
            return l - r
        if op == "*":
            return l * r
        if op == "%":
            if r == 0:
                raise RuntimeFailure(VeritError("DIV_ZERO", "modulo by zero", node=x.get("id")))
            if is_float:
                raise RuntimeFailure(VeritError("BAD_ARG", "modulo needs ints", node=x.get("id")))
            return l % r
        if op == "/":
            if r == 0:
                raise RuntimeFailure(VeritError("DIV_ZERO", "division by zero", node=x.get("id")))
            if is_float:
                return l / r
            q = abs(l) // abs(r)
            return -q if (l < 0) != (r < 0) else q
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
        if op == "<<":
            if r < 0:
                raise RuntimeFailure(VeritError("BAD_ARG", "negative shift", node=x.get("id")))
            return l << r
        if op == ">>":
            if r < 0:
                raise RuntimeFailure(VeritError("BAD_ARG", "negative shift", node=x.get("id")))
            return l >> r
        raise RuntimeFailure(VeritError("BAD_OP", f"unknown operator '{op}'", node=x.get("id")))

    def _app(self, x: dict, env: dict) -> Any:
        name = x["fn"]
        args = [self.eval_expr(a, env) for a in x["args"]]
        if name in self.fns:
            return self.call(name, args)
        if name == "print":
            self.stdout.write(args[0] + "\n")
            return 0
        if name == "readLine":
            line = self.stdin.readline()
            return "" if line == "" else line.rstrip("\n")
        if name == "readFile":
            with open(args[0], "r", encoding="utf-8") as f:
                return f.read()
        if name == "writeFile":
            with open(args[0], "w", encoding="utf-8") as f:
                f.write(args[1])
            return 0
        if name == "len":
            return len(args[0])
        if name == "size":
            return len(args[0])
        if name == "abs":
            return abs(args[0])
        if name == "min":
            return min(args[0], args[1])
        if name == "max":
            return max(args[0], args[1])
        if name == "gcd":
            a, b = abs(args[0]), abs(args[1])
            while b:
                a, b = b, a % b
            return a
        if name == "pow":
            if args[1] < 0:
                raise RuntimeFailure(VeritError("BAD_ARG", "pow: negative exponent", node=x.get("id")))
            return args[0] ** args[1]
        if name == "mapGet":
            import json as _json
            m = _json.loads(args[0]) if isinstance(args[0], str) else args[0]
            v = m.get(args[1])
            return _json.dumps(v) if v is not None else "null"
        if name == "jstr":
            import json as _json
            return _json.loads(args[0]) if args[0].startswith('"') else args[0]
        if name == "jnum":
            return int(args[0])
        if name == "jlen":
            import json as _json
            return len(_json.loads(args[0]))
        if name == "jelem":
            import json as _json
            return _json.dumps(_json.loads(args[0])[args[1]])
        if name == "jquote":
            import json as _json
            return _json.dumps(args[0])
        if name == "listPush":
            import json as _json
            v = _json.loads(args[1]) if isinstance(args[1], str) else args[1]
            if isinstance(args[0], str):
                l = _json.loads(args[0])
                l.append(v)
                return _json.dumps(l)
            return args[0] + [v]
        if name == "listSet":
            import json as _json
            v = _json.loads(args[2]) if isinstance(args[2], str) else args[2]
            if isinstance(args[0], str):
                l = _json.loads(args[0])
                l[args[1]] = v
                return _json.dumps(l)
            l = list(args[0])
            l[args[1]] = v
            return l
        if name == "mapPut":
            import json as _json
            v = _json.loads(args[2]) if isinstance(args[2], str) else args[2]
            if isinstance(args[0], str):
                m = _json.loads(args[0])
                m[args[1]] = v
                return _json.dumps(m)
            m = dict(args[0])
            m[args[1]] = v
            return m
        if name == "at":
            import json as _json
            if isinstance(args[0], list):
                return _json.dumps(args[0][args[1]])
            return args[0][args[1]]
        if name == "str":
            if isinstance(args[0], float):
                return f"{args[0]:g}"
            return str(args[0])
        if name == "substr":
            return args[0][args[1]:args[1] + args[2]]
        if name == "indexOf":
            return args[0].find(args[1])
        if name == "startsWith":
            return args[0].startswith(args[1])
        if name == "split":
            return json.dumps(args[0].split(args[1]))
        if name == "join":
            return args[1].join(json.loads(args[0]))
        if name == "charCodeAt":
            return ord(args[0][args[1]])
        if name == "fromCharCode":
            return chr(args[0])
        if name == "exec":
            return subprocess.run(args[0], shell=True).returncode
        if name == "printErr":
            sys.stderr.write(args[0] + "\n")
            return 0
        if name == "replace":
            return args[0].replace(args[1], args[2])
        if name == "trim":
            return args[0].strip()
        if name == "toUpper":
            return args[0].upper()
        if name == "toLower":
            return args[0].lower()
        if name == "contains":
            return args[1] in args[0]
        if name == "parseInt":
            try:
                return int(args[0].strip())
            except ValueError:
                raise RuntimeFailure(VeritError("BAD_ARG", f"parseInt: invalid integer '{args[0]}'", node=x.get("id")))
        if name == "parseFloat":
            try:
                return float(args[0].strip())
            except ValueError:
                raise RuntimeFailure(VeritError("BAD_ARG", f"parseFloat: invalid number '{args[0]}'", node=x.get("id")))
        if name == "floor":
            import math as _math
            return float(_math.floor(args[0]))
        if name == "ceil":
            import math as _math
            return float(_math.ceil(args[0]))
        if name == "round":
            import math as _math
            return float(_math.floor(args[0] + 0.5)) if args[0] >= 0 else float(-_math.floor(-args[0] + 0.5))
        if name == "sqrt":
            import math as _math
            if args[0] < 0:
                raise RuntimeFailure(VeritError("BAD_ARG", "sqrt of negative", node=x.get("id")))
            return _math.sqrt(args[0])
        if name == "listMap":
            import json as _json
            lst = args[1]
            if isinstance(lst, str):
                lst = _json.loads(lst)
            return _json.dumps([self.call(args[0], [_json.loads(e) if isinstance(e, str) and e.startswith(("[", "{")) else (int(e) if isinstance(e, str) and e.lstrip("-").isdigit() else e)]) for e in lst])
        if name == "listFilter":
            import json as _json
            lst = args[1]
            if isinstance(lst, str):
                lst = _json.loads(lst)
            return _json.dumps([e for e in lst if _truthy(self.call(args[0], [int(e) if isinstance(e, str) and e.lstrip("-").isdigit() else e]))])
        if name == "argCount":
            return len(self.argv)
        if name == "arg":
            return self.argv[args[0]]
        raise RuntimeFailure(VeritError("UNKNOWN_FN", f"call to unknown function '{name}'", node=x.get("id")))


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    raise RuntimeFailure(VeritError("TYPE_MISMATCH", "condition must be bool"))


def run_module(module: list[dict], stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout,
               argv: list[str] | None = None) -> Any:
    return Interp(module, stdin, stdout, argv).call("main", [])
