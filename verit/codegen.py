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
static int verit_argc_g;
static char **verit_argv_g;
static char *verit_substr(const char *s, long i, long n) {
    char *b = malloc(n + 1);
    memcpy(b, s + i, n);
    b[n] = 0;
    return b;
}
static long verit_indexOf(const char *s, const char *sub) {
    const char *p = strstr(s, sub);
    return p ? (long)(p - s) : -1;
}
static char *verit_escape(const char *s) {
    size_t n = strlen(s), cap = n * 6 + 1;
    char *b = malloc(cap);
    size_t o = 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == 34 || c == 92) { b[o++] = 92; b[o++] = (char)c; }
        else if (c == 10) { b[o++] = 92; b[o++] = 'n'; }
        else if (c == 9) { b[o++] = 92; b[o++] = 't'; }
        else b[o++] = (char)c;
    }
    b[o] = 0;
    return b;
}
static char *verit_split(const char *s, const char *sep) {
    size_t sl = strlen(sep), cap = strlen(s) * 6 + 16;
    char *out = malloc(cap);
    size_t o = 0;
    out[o++] = '[';
    const char *p = s, *q;
    int first = 1;
    while ((q = strstr(p, sep)) != NULL) {
        char *seg = malloc(q - p + 1);
        memcpy(seg, p, q - p);
        seg[q - p] = 0;
        char *e = verit_escape(seg);
        if (!first) out[o++] = ',';
        first = 0;
        out[o++] = '"';
        strcpy(out + o, e);
        o += strlen(e);
        out[o++] = '"';
        free(seg);
        free(e);
        p = q + sl;
    }
    char *e = verit_escape(p);
    if (!first) out[o++] = ',';
    out[o++] = '"';
    strcpy(out + o, e);
    o += strlen(e);
    out[o++] = '"';
    free(e);
    out[o++] = ']';
    out[o] = 0;
    return out;
}
static char *verit_join(const char *arr, const char *sep) {
    size_t cap = strlen(arr) + strlen(sep) * 16 + 16;
    char *out = malloc(cap);
    size_t o = 0;
    const char *p = arr + 1;
    int first = 1;
    while (*p && *p != ']') {
        if (*p == ',') { p++; continue; }
        if (*p == '"') {
            p++;
            if (!first) { strcpy(out + o, sep); o += strlen(sep); }
            first = 0;
            while (*p && *p != '"') {
                if (*p == 92 && p[1]) {
                    p++;
                    if (*p == 'n') out[o++] = 10;
                    else if (*p == 't') out[o++] = 9;
                    else out[o++] = *p;
                    p++;
                } else {
                    out[o++] = *p++;
                }
            }
            if (*p == '"') p++;
        } else {
            while (*p && *p != ',' && *p != ']') p++;
        }
    }
    out[o] = 0;
    return out;
}
static char *verit_replace(const char *s, const char *from, const char *to) {
    size_t fl = strlen(from), tl = strlen(to), cap = strlen(s) * (tl + 1) + 1;
    char *out = malloc(cap);
    size_t o = 0;
    const char *p = s;
    while (*p) {
        if (strncmp(p, from, fl) == 0) {
            strcpy(out + o, to);
            o += tl;
            p += fl;
        } else {
            out[o++] = *p++;
        }
    }
    out[o] = 0;
    return out;
}
static char *verit_fromCharCode(long n) {
    char *b = malloc(2);
    b[0] = (char)n;
    b[1] = 0;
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
            if name in self.fns:
                return self.fns[name].get("returns", "int")
            return {"print": "int", "readLine": "string", "readFile": "string",
                    "writeFile": "int", "len": "int", "at": "string", "str": "string",
                    "substr": "string", "indexOf": "int", "startsWith": "bool",
                    "split": "string", "join": "string", "charCodeAt": "int",
                    "fromCharCode": "string", "exec": "int", "argCount": "int",
                    "arg": "string", "printErr": "int", "replace": "string"}.get(name, "int")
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
            if name == "substr":
                return f'verit_substr({args[0]}, {args[1]}, {args[2]})'
            if name == "indexOf":
                return f'verit_indexOf({args[0]}, {args[1]})'
            if name == "startsWith":
                return f'(strncmp({args[0]}, {args[1]}, strlen({args[1]})) == 0)'
            if name == "split":
                return f'verit_split({args[0]}, {args[1]})'
            if name == "join":
                return f'verit_join({args[0]}, {args[1]})'
            if name == "charCodeAt":
                return f'((long)(unsigned char){args[0]}[{args[1]}])'
            if name == "fromCharCode":
                return f'verit_fromCharCode({args[0]})'
            if name == "exec":
                return f'((long)system({args[0]}))'
            if name == "printErr":
                return f'(fprintf(stderr, "%s\\n", {args[0]}), 0L)' 
            if name == "replace":
                return f'verit_replace({args[0]}, {args[1]}, {args[2]})'
            if name == "argCount":
                return '((long)(verit_argc_g - 1))'
            if name == "arg":
                return f'verit_argv_g[{args[0]} + 1]'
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
        retc = self.ctype(fn.get("returns", "int"))
        lines = [f"static {retc} {_cname(name)}({params}) {{"]
        for req in fn["requires"]:
            lines.append(f'  if (!({self.expr(req)})) verit_fail("REQUIRES_FAIL", "requires violated", "{req.get("id", "")}");')
        for e in fn["body"][:-1]:
            lines.append(f"  (void)({self.expr(e)});")
        last = fn["body"][-1]
        lines.append(f"  {retc} ret = {self.expr(last)};")
        for ens in fn["ensures"]:
            lines.append(f'  if (!({self.expr(ens)})) verit_fail("ENSURES_FAIL", "ensures violated", "{ens.get("id", "")}");')
        lines.append("  return ret;")
        lines.append("}")
        return "\n".join(lines)


def gen_c(module: list[dict]) -> str:
    g = _Gen(module)
    parts = [_HEADER]
    parts.append("\n".join(
        f'static {g.ctype(f.get("returns", "int"))} {_cname(f["name"])}({", ".join(g.ctype(t) + " " + p.replace("-", "_") for p, t in zip(f["params"], g.ptypes.get(f["name"], []))) or "void"});'
        for f in module))
    parts.append("")
    for f in module:
        parts.append(g.gen_fn(f))
        parts.append("")
    if any(f["name"] == "main" for f in module):
        parts.append("int main(int argc, char **argv) {\n  verit_argc_g = argc;\n  verit_argv_g = argv;\n  verit_main();\n  return 0;\n}")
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
