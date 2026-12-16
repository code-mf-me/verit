"""C code generation: canonical AST -> C source -> native Linux binary via cc.

Type-directed mapping: int/bool -> long, string -> char*. User functions are
int-valued (v1). Contracts are enforced at run time in the generated binary,
aborting with a structured JSON error on stderr (same codes as the interpreter).
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile

from .checker import infer_param_types
from .errors import VeritError

_HEADER = """#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void verit_fail(const char *code, const char *msg, const char *node) {
    fprintf(stderr, "{\\"code\\":\\"%s\\",\\"message\\":\\"%s\\",\\"node\\":\\"%s\\"}\\n", code, msg, node ? node : "");
    exit(1);
}
static char *verit_concat(const char *a, const char *b) {
    char *r = malloc(strlen(a) + strlen(b) + 1);
    strcpy(r, a);
    strcat(r, b);
    return r;
}
static char *verit_str(long n) {
    char *b = malloc(32);
    snprintf(b, 32, "%ld", n);
    return b;
}
"""

_ARITH = {"+", "-", "*", "%"}


def _cname(name: str) -> str:
    return "verit_" + name.replace("-", "_")


class _Gen:
    def __init__(self, module: list[dict]):
        self.module = module
        self.fns = {f["name"]: f for f in module}
        self.ptypes = infer_param_types(module)
        self.env: dict[str, str] = {}

    def typeof(self, x: dict) -> str:
        k = x["kind"]
        if k == "num":
            return "int"
        if k == "bool":
            return "bool"
        if k == "str":
            return "string"
        if k == "var":
            return self.env.get(x["name"], "int")
        if k == "binop":
            op = x["op"]
            if op == "+" and (self.typeof(x["lhs"]) == "string" or self.typeof(x["rhs"]) == "string"):
                return "string"
            if op in _ARITH:
                return "int"
            return "bool"
        if k == "begin":
            t = "int"
            for e in x["body"]:
                t = self.typeof(e)
            return t
        if k == "if":
            return self.typeof(x["then"])
        if k == "let":
            vt = self.typeof(x["value"])
            saved = dict(self.env)
            self.env[x["name"]] = vt
            bt = self.typeof(x["body"])
            self.env = saved
            return bt
        if k == "app":
            name = x["fn"]
            return {"print": "int", "readLine": "string", "readFile": "string",
                    "writeFile": "int", "len": "int", "at": "string", "str": "string"}.get(name, "int")
        return "int"

    def ctype(self, t: str) -> str:
        return "char *" if t == "string" else "long"

    def expr(self, x: dict) -> str:
        k = x["kind"]
        if k == "num":
            return str(x["value"])
        if k == "bool":
            return "1" if x["value"] else "0"
        if k == "str":
            return json.dumps(x["value"])
        if k == "var":
            return self.cenv.get(x["name"], x["name"]) if hasattr(self, "cenv") else x["name"]
        if k == "binop":
            op = x["op"]
            if op == "and":
                return f'({self.expr(x["lhs"])} && {self.expr(x["rhs"])})'
            if op == "or":
                return f'({self.expr(x["lhs"])} || {self.expr(x["rhs"])})'
            if op == "not":
                return f'!({self.expr(x["lhs"])})'
            l, r = self.expr(x["lhs"]), self.expr(x["rhs"])
            if op in ("=", "!="):
                if self.typeof(x["lhs"]) == "string" or self.typeof(x["rhs"]) == "string":
                    eq = f'(strcmp({l}, {r}) == 0)'
                else:
                    eq = f'({l} == {r})'
                return eq if op == "=" else f'!{eq}'
            if op == "+" and (self.typeof(x["lhs"]) == "string" or self.typeof(x["rhs"]) == "string"):
                return f'verit_concat({l}, {r})'
            if op == "%":
                return (f'({r} == 0 ? (verit_fail("DIV_ZERO", "modulo by zero", "{x.get("id", "")}"), 0L) '
                        f': {l} % {r})')
            return f'({l} {op} {r})'
        if k == "begin":
            stmts = " ".join(f"(void)({self.expr(e)});" for e in x["body"][:-1])
            return f'({{ {stmts} {self.expr(x["body"][-1])}; }})'
        if k == "if":
            return f'({self.expr(x["cond"])} ? ({self.expr(x["then"])}) : ({self.expr(x["otherwise"])}))'
        if k == "let":
            vt = self.typeof(x["value"])
            saved = dict(self.env)
            self.env[x["name"]] = vt
            cname = x["name"].replace("-", "_")
            self.cenv[x["name"]] = cname
            val = self.expr(x["value"])
            body = self.expr(x["body"])
            self.env = saved
            return f'({{ {self.ctype(vt)} {cname} = {val}; {body}; }})'
        if k == "app":
            name = x["fn"]
            args = [self.expr(a) for a in x["args"]]
            if name == "print":
                return f'(printf("%s\\n", {args[0]}), 0L)'
            if name == "readLine":
                return ('({ char *b = malloc(65536); if (!fgets(b, 65536, stdin)) b[0] = 0; '
                        'else { char *nl = strchr(b, (char)10); if (nl) *nl = 0; } b; })')
            if name == "readFile":
                return (f'({{ FILE *f = fopen({args[0]}, "r"); if (!f) '
                        f'verit_fail("IO_ERROR", "cannot open file for reading", "{x.get("id", "")}"); '
                        f'static char b[1 << 22]; size_t n = fread(b, 1, sizeof(b) - 1, f); b[n] = 0; fclose(f); b; }})')
            if name == "writeFile":
                return (f'({{ FILE *f = fopen({args[0]}, "w"); if (!f) '
                        f'verit_fail("IO_ERROR", "cannot open file for writing", "{x.get("id", "")}"); '
                        f'fputs({args[1]}, f); fclose(f); 0L; }})')
            if name == "len":
                return f'((long)strlen({args[0]}))'
            if name == "at":
                return (f'({{ char *b = malloc(2); b[0] = {args[0]}[{args[1]}]; b[1] = 0; b; }})')
            if name == "str":
                return f'verit_str({args[0]})'
            if name in self.fns:
                return f'{_cname(name)}({", ".join(args)})'
            raise VeritError("UNKNOWN_FN", f"call to unknown function '{name}'", node=x.get("id"))
        raise VeritError("BAD_NODE", f"cannot generate node kind {k!r}", node=x.get("id"))

    def gen_fn(self, fn: dict) -> str:
        name = fn["name"]
        ptypes = self.ptypes.get(name, ["int"] * len(fn["params"]))
        self.env = {p: t for p, t in zip(fn["params"], ptypes)}
        cparams = [p.replace("-", "_") for p in fn["params"]]
        self.cenv = dict(zip(fn["params"], cparams))
        params = ", ".join(f'{self.ctype(t)} {cp}' for cp, t in zip(cparams, ptypes)) or "void"
        lines = [f"static long {_cname(name)}({params}) {{"]
        for req in fn["requires"]:
            lines.append(f'  if (!({self.expr(req)})) verit_fail("REQUIRES_FAIL", "requires violated", "{req.get("id", "")}");')
        for e in fn["body"][:-1]:
            lines.append(f"  (void)({self.expr(e)});")
        last = fn["body"][-1]
        lines.append(f"  long ret = {self.expr(last)};")
        for ens in fn["ensures"]:
            lines.append(f'  if (!({self.expr(ens)})) verit_fail("ENSURES_FAIL", "ensures violated", "{ens.get("id", "")}");')
        lines.append("  return ret;")
        lines.append("}")
        return "\n".join(lines)


def gen_c(module: list[dict]) -> str:
    g = _Gen(module)
    parts = [_HEADER]
    parts.append("\n".join(
        f'static long {_cname(f["name"])}({", ".join(g.ctype(t) + " " + p.replace("-", "_") for p, t in zip(f["params"], g.ptypes.get(f["name"], []))) or "void"});'
        for f in module))
    parts.append("")
    for f in module:
        parts.append(g.gen_fn(f))
        parts.append("")
    if any(f["name"] == "main" for f in module):
        parts.append("int main(void) {\n  verit_main();\n  return 0;\n}")
    return "\n".join(parts)


def compile_native(module: list[dict], out_path: str, cc: str = "cc") -> None:
    src = gen_c(module)
    with tempfile.NamedTemporaryFile("w", suffix=".c", delete=False) as f:
        f.write(src)
        c_path = f.name
    try:
        r = subprocess.run([cc, "-O1", "-o", out_path, c_path], capture_output=True, text=True)
        if r.returncode != 0:
            raise VeritError("CODEGEN", f"C compiler failed: {r.stderr.strip()}")
    finally:
        os.unlink(c_path)
