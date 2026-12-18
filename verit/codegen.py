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

from .checker import _ARITH, _BITWISE, _compat, infer_param_types
from .errors import VeritError

_HEADER = """#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#ifndef _WIN32
#include <sys/wait.h>
#endif
#include <setjmp.h>

static long verit_system(const char *cmd) {
#ifdef _WIN32
    return (long)system(cmd);
#else
    return (long)WEXITSTATUS(system(cmd));
#endif
}

static jmp_buf verit_jb[16];
static int verit_jb_sp = 0;
static char verit_err_code[64];
static void verit_fail(const char *code, const char *msg, const char *node);
static long verit_gcd(long a, long b) {
    a = a < 0 ? -a : a; b = b < 0 ? -b : b;
    while (b) { long t = a % b; a = b; b = t; }
    return a;
}
static long verit_pow(long a, long b) {
    if (b < 0) verit_fail("BAD_ARG", "pow: negative exponent", "");
    long r = 1;
    while (b > 0) { if (b & 1) r *= a; a *= a; b >>= 1; }
    return r;
}
static void verit_fail(const char *code, const char *msg, const char *node) {
    if (verit_jb_sp > 0) {
        snprintf(verit_err_code, sizeof(verit_err_code), "%s", code);
        longjmp(verit_jb[--verit_jb_sp], 1);
    }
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
static char *verit_strf(double x) {
    char *b = malloc(64);
    snprintf(b, 64, "%g", x);
    return b;
}
static double verit_parseFloat(const char *s) { return strtod(s, 0); }
static double verit_floor(double x) { double t = (double)(long)x; return t > x ? t - 1.0 : t; }
static double verit_ceil(double x) { double t = (double)(long)x; return t < x ? t + 1.0 : t; }
static double verit_round(double x) { return (double)(long)(x >= 0 ? x + 0.5 : x - 0.5); }
static double verit_sqrt(double x) { if (x <= 0) return 0; double r = x; for (int i = 0; i < 48; i++) r = 0.5 * (r + x / r); return r; }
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
static char *verit_trim(const char *s) {
    while (isspace((unsigned char)*s)) s++;
    size_t n = strlen(s);
    while (n > 0 && isspace((unsigned char)s[n - 1])) n--;
    char *b = malloc(n + 1);
    memcpy(b, s, n);
    b[n] = 0;
    return b;
}
static char *verit_toUpper(const char *s) {
    char *b = malloc(strlen(s) + 1);
    for (size_t i = 0; s[i]; i++) b[i] = (char)toupper((unsigned char)s[i]);
    b[strlen(s)] = 0;
    return b;
}
static char *verit_toLower(const char *s) {
    char *b = malloc(strlen(s) + 1);
    for (size_t i = 0; s[i]; i++) b[i] = (char)tolower((unsigned char)s[i]);
    b[strlen(s)] = 0;
    return b;
}

static const char *verit_jskip(const char *p) {
    while (*p == 32 || *p == 9 || *p == 10 || *p == 13) p++;
    return p;
}
static const char *verit_jvale(const char *p) {
    p = verit_jskip(p);
    if (*p == 34) {
        p++;
        while (*p && *p != 34) { if (*p == 92 && p[1]) p++; p++; }
        if (*p == 34) p++;
        return p;
    }
    if (*p == 91 || *p == 123) {
        char open = *p;
        char close = (open == 91) ? 93 : 125;
        int depth = 0;
        while (*p) {
            if (*p == 34) {
                p++;
                while (*p && *p != 34) { if (*p == 92 && p[1]) p++; p++; }
                if (*p == 34) p++;
                continue;
            }
            if (*p == open) depth++;
            else if (*p == close) { depth--; if (depth == 0) { p++; return p; } }
            p++;
        }
        return p;
    }
    while (*p && *p != 44 && *p != 93 && *p != 125) p++;
    return p;
}
static long verit_ajlen(const char *arr) {
    const char *p = verit_jskip(arr);
    if (*p != 91) return 0;
    p = verit_jskip(p + 1);
    if (*p == 93) return 0;
    long n = 1;
    while (*p) {
        p = verit_jvale(p);
        p = verit_jskip(p);
        if (*p == 44) { n++; p = verit_jskip(p + 1); }
        else break;
    }
    return n;
}
static char *verit_ajelem(const char *arr, long i) {
    const char *p = verit_jskip(arr);
    if (*p != 91) return "null";
    p = verit_jskip(p + 1);
    long idx = 0;
    while (*p && *p != 93) {
        const char *e = verit_jvale(p);
        if (idx == i) {
            char *b = malloc(e - p + 1);
            memcpy(b, p, e - p);
            b[e - p] = 0;
            return b;
        }
        idx++;
        p = verit_jskip(e);
        if (*p == 44) p = verit_jskip(p + 1);
        else break;
    }
    return "null";
}
static long verit_len(const char *s) {
    const char *p = verit_jskip(s);
    if (*p == 91) return verit_ajlen(s);
    return (long)strlen(s);
}
static long verit_call1(const char *name, long a);
static char *verit_listMap(const char *fn, const char *arr) {
    long n = verit_ajlen(arr);
    char *out = malloc(strlen(arr) * 4 + 16);
    size_t o = 0;
    out[o++] = '[';
    for (long i = 0; i < n; i++) {
        char *e = verit_ajelem(arr, i);
        long r = verit_call1(fn, atol(e));
        char buf[32];
        snprintf(buf, 32, "%ld", r);
        if (i) out[o++] = ',';
        strcpy(out + o, buf);
        o += strlen(buf);
        free(e);
    }
    out[o++] = ']';
    out[o] = 0;
    return out;
}
static char *verit_listFilter(const char *fn, const char *arr) {
    long n = verit_ajlen(arr);
    char *out = malloc(strlen(arr) * 2 + 4);
    size_t o = 0;
    out[o++] = '[';
    int first = 1;
    for (long i = 0; i < n; i++) {
        char *e = verit_ajelem(arr, i);
        if (verit_call1(fn, atol(e))) {
            if (!first) out[o++] = ',';
            first = 0;
            size_t el = strlen(e);
            memcpy(out + o, e, el);
            o += el;
        }
        free(e);
    }
    out[o++] = ']';
    out[o] = 0;
    return out;
}
static char *verit_at(const char *s, long i) {
    const char *p = verit_jskip(s);
    if (*p == 91) return verit_ajelem(s, i);
    char *b = malloc(2);
    b[0] = s[i];
    b[1] = 0;
    return b;
}
static char *verit_jfield(const char *obj, const char *key) {
    const char *p = verit_jskip(obj);
    if (*p != 123) return "null";
    p = verit_jskip(p + 1);
    while (*p && *p != 125) {
        p = verit_jskip(p);
        if (*p != 34) return "null";
        const char *ks = ++p;
        while (*p && *p != 34) { if (*p == 92 && p[1]) p++; p++; }
        size_t klen = (size_t)(p - ks);
        if (*p == 34) p++;
        p = verit_jskip(p);
        if (*p == 58) p++;
        const char *v = verit_jvale(p);
        if (klen == strlen(key) && strncmp(ks, key, klen) == 0) {
            char *b = malloc(v - p + 1);
            memcpy(b, p, v - p);
            b[v - p] = 0;
            return b;
        }
        p = verit_jskip(v);
        if (*p == 44) p = verit_jskip(p + 1);
        else break;
    }
    return "null";
}
static char *verit_jstr(const char *s) {
    size_t n = strlen(s);
    char *b = malloc(n + 1);
    size_t o = 0;
    const char *p = s;
    if (*p == 34) p++;
    while (*p && *p != 34) {
        if (*p == 92 && p[1]) {
            p++;
            if (*p == 110) b[o++] = 10;
            else if (*p == 116) b[o++] = 9;
            else b[o++] = *p;
            p++;
        } else b[o++] = *p++;
    }
    b[o] = 0;
    return b;
}

static char *verit_jquote(const char *s) {
    char *e = verit_escape(s);
    size_t n = strlen(e);
    char *b = malloc(n + 3);
    b[0] = 34;
    strcpy(b + 1, e);
    b[n + 1] = 34;
    b[n + 2] = 0;
    free(e);
    return b;
}
static char *verit_listPush(const char *arr, const char *elem) {
    size_t al = strlen(arr), el = strlen(elem);
    int empty = (al >= 2 && arr[1] == 91 + 0 && 0);
    const char *p = verit_jskip(arr);
    int isempty = (p[0] == 91 && verit_jskip(p + 1)[0] == 93);
    char *b = malloc(al + el + 4);
    if (isempty) {
        b[0] = 91;
        memcpy(b + 1, elem, el);
        b[1 + el] = 93;
        b[2 + el] = 0;
    } else {
        memcpy(b, arr, al - 1);
        b[al - 1] = 44;
        memcpy(b + al, elem, el);
        b[al + el] = 93;
        b[al + el + 1] = 0;
    }
    return b;
}
static char *verit_listSet(const char *arr, long i, const char *elem) {
    size_t el = strlen(elem);
    const char *p = verit_jskip(arr);
    if (*p != 91) return "[]";
    char *out = malloc(strlen(arr) + el + 4);
    size_t o = 0;
    out[o++] = 91;
    p = verit_jskip(p + 1);
    long idx = 0;
    int first = 1;
    while (*p && *p != 93) {
        const char *e = verit_jvale(p);
        if (!first) out[o++] = 44;
        first = 0;
        if (idx == i) {
            memcpy(out + o, elem, el);
            o += el;
        } else {
            memcpy(out + o, p, e - p);
            o += (size_t)(e - p);
        }
        idx++;
        p = verit_jskip(e);
        if (*p == 44) p = verit_jskip(p + 1);
        else break;
    }
    out[o++] = 93;
    out[o] = 0;
    return out;
}
static char *verit_mapPut(const char *obj, const char *key, const char *val) {
    size_t kl = strlen(key), vl = strlen(val);
    char *qk = verit_jquote(key);
    size_t qkl = strlen(qk);
    const char *p = verit_jskip(obj);
    if (*p != 123) {
        char *b = malloc(qkl + vl + 8);
        b[0] = 123;
        size_t o = 1;
        memcpy(b + o, qk, strlen(qk)); o += strlen(qk);
        b[o++] = 58;
        memcpy(b + o, val, vl); o += vl;
        b[o++] = 125;
        b[o] = 0;
        free(qk);
        return b;
    }
    char *out = malloc(strlen(obj) + qkl + vl + 8);
    size_t o = 0;
    out[o++] = 123;
    p = verit_jskip(p + 1);
    int first = 1, done = 0;
    while (*p && *p != 125) {
        p = verit_jskip(p);
        if (*p != 34) break;
        const char *ks = ++p;
        while (*p && *p != 34) { if (*p == 92 && p[1]) p++; p++; }
        size_t klen = (size_t)(p - ks);
        if (*p == 34) p++;
        p = verit_jskip(p);
        if (*p == 58) p++;
        const char *v = verit_jvale(p);
        int match = (klen == kl && strncmp(ks, key, klen) == 0);
        if (!first) out[o++] = 44;
        first = 0;
        if (match) {
            memcpy(out + o, qk, strlen(qk)); o += strlen(qk);
            out[o++] = 58;
            memcpy(out + o, val, vl); o += vl;
            done = 1;
        } else {
            memcpy(out + o, ks - 1, (size_t)(v - ks) + 1);
            o += (size_t)(v - ks) + 1;
        }
        p = verit_jskip(v);
        if (*p == 44) p = verit_jskip(p + 1);
        else break;
    }
    if (!done) {
        if (!first) out[o++] = 44;
        memcpy(out + o, qk, strlen(qk)); o += strlen(qk);
        out[o++] = 58;
        memcpy(out + o, val, vl); o += vl;
    }
    out[o++] = 125;
    out[o] = 0;
    free(qk);
    return out;
}
"""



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
        if k == "float":
            return "float"
        if k == "bool":
            return "bool"
        if k == "str":
            return "string"
        if k == "var":
            return self.env.get(x["name"], "int")
        if k == "binop":
            op = x["op"]
            lt = self.typeof(x["lhs"])
            rt = self.typeof(x["rhs"]) if "rhs" in x else None
            if op == "+" and (lt == "string" or rt == "string"):
                return "string"
            if op in _ARITH:
                return "float" if "float" in (lt, rt) else "int"
            if op in _BITWISE or op == "~":
                return "int"
            return "bool"
        if k == "begin":
            t = "int"
            for e in x["body"]:
                t = self.typeof(e)
            return t
        if k == "if":
            return self.typeof(x["then"])
        if k == "cond":
            t = "int"
            for test, body in x["clauses"]:
                self.typeof(test)
                t = self.typeof(body)
            return t
        if k == "match":
            self.typeof(x["expr"])
            t = "int"
            for pat, body in x["clauses"]:
                if pat is not None:
                    self.typeof(pat)
                t = self.typeof(body)
            return t
        if k == "let":
            vt = self.typeof(x["value"])
            saved = dict(self.env)
            self.env[x["name"]] = vt
            bt = self.typeof(x["body"])
            self.env = saved
            return bt
        if k == "list":
            return "list"
        if k == "map":
            return "map"
        if k == "app":
            name = x["fn"]
            if name in self.fns:
                return self.fns[name].get("returns", "int")
            return {"print": "int", "readLine": "string", "readFile": "string",
                    "writeFile": "int", "len": "int", "size": "int", "at": "string", "str": "string",
                    "substr": "string", "indexOf": "int", "startsWith": "bool",
                    "split": "string", "join": "string", "charCodeAt": "int",
                    "fromCharCode": "string", "exec": "int", "argCount": "int",
                    "arg": "string", "printErr": "int", "replace": "string",
                    "mapGet": "string", "jstr": "string", "jnum": "int", "jlen": "int", "jelem": "string", "jquote": "string",
                    "listPush": "list", "listSet": "list", "mapPut": "map",
                    "abs": "int", "min": "int", "max": "int", "gcd": "int", "pow": "int",
                    "trim": "string", "toUpper": "string", "toLower": "string",
                    "contains": "bool", "parseInt": "int",
                    "parseFloat": "float", "floor": "float", "ceil": "float", "round": "float", "sqrt": "float",
                    "listMap": "list", "listFilter": "list"}.get(name, "int")
        if k == "try":
            bt = self.typeof(x["body"])
            saved = dict(self.env)
            self.env[x["catch"]] = "string"
            ht = self.typeof(x["handler"])
            self.env = saved
            if not _compat(bt, ht):
                return "any"
            return ht if bt == "any" else bt
        if k == "for":
            self.typeof(x["list"])
            saved = dict(self.env)
            self.env[x["var"]] = "string"
            bt = self.typeof(x["body"])
            self.env = saved
            return bt
        if k == "fold":
            it = self.typeof(x["init"])
            saved = dict(self.env)
            self.env[x["var"]] = "string"
            self.env["acc"] = it
            bt = self.typeof(x["body"])
            self.env = saved
            return it if it != "any" else bt
        return "int"

    def ctype(self, t: str) -> str:
        if t in ("string", "list", "map"):
            return "char *"
        if t == "float":
            return "double"
        return "long"

    def expr(self, x: dict) -> str:
        k = x["kind"]
        if k == "num":
            return str(x["value"])
        if k == "float":
            v = str(x["value"])
            return v if "." in v else v + ".0"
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
            if op == "~":
                return f'(~{self.expr(x["lhs"])})'
            l, r = self.expr(x["lhs"]), self.expr(x["rhs"])
            lt2 = self.typeof(x["lhs"])
            rt2 = self.typeof(x["rhs"])
            is_float = "float" in (lt2, rt2)
            if op in ("=", "!="):
                if "string" in (lt2, rt2) or "list" in (lt2, rt2) or "map" in (lt2, rt2):
                    eq = f'(strcmp({l}, {r}) == 0)'
                elif is_float:
                    eq = f'((double)({l}) == (double)({r}))'
                else:
                    eq = f'({l} == {r})'
                return eq if op == "=" else f'!{eq}'
            if op in ("<", "<=", ">", ">="):
                if "string" in (lt2, rt2) or "list" in (lt2, rt2) or "map" in (lt2, rt2):
                    return f'(strcmp({l}, {r}) {op} 0)'
                if is_float:
                    return f'((double)({l}) {op} (double)({r}))'
            if op == "+" and (lt2 == "string" or rt2 == "string"):
                return f'verit_concat({l}, {r})'
            if op == "%":
                return (f'({r} == 0 ? (verit_fail("DIV_ZERO", "modulo by zero", "{x.get("id", "")}"), 0L) '
                        f': {l} % {r})')
            if op == "/":
                if is_float:
                    return (f'((double)({r}) == 0 ? (verit_fail("DIV_ZERO", "division by zero", "{x.get("id", "")}"), 0.0) '
                            f': (double)({l}) / (double)({r}))')
                return (f'({r} == 0 ? (verit_fail("DIV_ZERO", "division by zero", "{x.get("id", "")}"), 0L) '
                        f': {l} / {r})')
            if op in _ARITH and is_float:
                return f'((double)({l}) {op} (double)({r}))'
            return f'({l} {op} {r})' 
        if k == "begin":
            stmts = " ".join(f"(void)({self.expr(e)});" for e in x["body"][:-1])
            return f'({{ {stmts} {self.expr(x["body"][-1])}; }})'
        if k == "if":
            return f'({self.expr(x["cond"])} ? ({self.expr(x["then"])}) : ({self.expr(x["otherwise"])}))'
        if k == "cond":
            out = f'(verit_fail("NO_MATCH", "cond: no clause matched", "{x.get("id", "")}"), 0L)'
            for test, body in reversed(x["clauses"]):
                out = f'({self.expr(test)} ? ({self.expr(body)}) : {out})'
            return out
        if k == "match":
            et = self.typeof(x["expr"])
            ev = self.expr(x["expr"])
            cty = "const char*" if et == "string" else "long"
            fail = f'(verit_fail("NO_MATCH", "match: no clause matched", "{x.get("id", "")}"), 0L)'
            out = fail
            for pat, body in reversed(x["clauses"]):
                bv = self.expr(body)
                if pat is None:
                    out = f'({bv})'
                else:
                    pv = self.expr(pat)
                    cmp = f'(strcmp(_mv, {pv}) == 0)' if et == "string" else f'(_mv == {pv})'
                    out = f'({cmp} ? ({bv}) : {out})'
            return f'({{ {cty} _mv = {ev}; {out}; }})' 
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
        if k == "list":
            parts = []
            for e in x["items"]:
                t = self.typeof(e)
                ce = self.expr(e)
                if t == "string":
                    parts.append(f'verit_jquote({ce})')
                elif t == "bool":
                    parts.append(f'({ce} ? "1" : "0")')
                elif t == "float":
                    parts.append(f'verit_strf({ce})')
                else:
                    parts.append(f'verit_str({ce})')
            if not parts:
                return '"[]"'
            out = '"["'
            for i, pe in enumerate(parts):
                if i:
                    out = f'verit_concat({out}, ",")'
                out = f'verit_concat({out}, {pe})'
            return f'verit_concat({out}, "]")'
        if k == "map":
            parts = []
            for kk, vv in x["pairs"]:
                kc = self.expr(kk)
                vt = self.typeof(vv)
                vc = self.expr(vv)
                if vt == "string":
                    vpart = f'verit_jquote({vc})'
                elif vt == "bool":
                    vpart = f'({vc} ? "1" : "0")'
                elif vt in ("list", "map"):
                    vpart = vc
                elif vt == "float":
                    vpart = f'verit_strf({vc})'
                else:
                    vpart = f'verit_str({vc})'
                parts.append(f'verit_concat(verit_concat(verit_jquote({kc}), ":"), {vpart})')
            if not parts:
                return '"{}"'
            out = '"{"'
            for i, pe in enumerate(parts):
                if i:
                    out = f'verit_concat({out}, ",")'
                out = f'verit_concat({out}, {pe})'
            return f'verit_concat({out}, "}}")'
        if k == "for":
            lc = self.expr(x["list"])
            saved = dict(self.env)
            self.env[x["var"]] = "string"
            bt = self.typeof(x["body"])
            bc = self.expr(x["body"])
            self.env = saved
            ct = self.ctype(bt)
            vn = x["var"].replace("-", "_")
            return (f'({{ {ct} verit_for_r = 0; long verit_for_n = verit_ajlen({lc}); '
                    f'for (long verit_for_i = 0; verit_for_i < verit_for_n; verit_for_i++) {{ '
                    f'const char *{vn} = verit_ajelem({lc}, verit_for_i); verit_for_r = ({bc}); }} verit_for_r; }})')
        if k == "fold":
            it = self.typeof(x["init"])
            ic = self.expr(x["init"])
            lc = self.expr(x["list"])
            saved = dict(self.env)
            self.env[x["var"]] = "string"
            self.env["acc"] = it
            bt = self.typeof(x["body"])
            bc = self.expr(x["body"])
            self.env = saved
            ct = self.ctype(it)
            vn = x["var"].replace("-", "_")
            return (f'({{ {ct} acc = ({ic}); long verit_for_n = verit_ajlen({lc}); '
                    f'for (long verit_for_i = 0; verit_for_i < verit_for_n; verit_for_i++) {{ '
                    f'const char *{vn} = verit_ajelem({lc}, verit_for_i); acc = ({bc}); }} acc; }})')
        if k == "try":
            bt = self.typeof(x["body"])
            saved = dict(self.env)
            self.env[x["catch"]] = "string"
            ht = self.typeof(x["handler"])
            t = ht if bt == "any" else bt
            ct = self.ctype(t)
            body = self.expr(x["body"])
            handler = self.expr(x["handler"])
            self.env = saved
            name = x["catch"].replace("-", "_")
            return (f'({{ volatile {ct} verit_try_r; if (verit_jb_sp < 16) {{ verit_jb_sp++; '
                    f'if (setjmp(verit_jb[verit_jb_sp - 1]) == 0) {{ verit_try_r = ({body}); verit_jb_sp--; }} else {{ '
                    f'const char *{name} = verit_err_code; verit_try_r = ({handler}); }} }} else {{ '
                    f'verit_fail("TRY_OVERFLOW", "try nesting too deep", "{x.get("id", "")}"); }} verit_try_r; }})')
        if k == "app":
            name = x["fn"]
            args = [self.expr(a) for a in x["args"]]
            if name == "listMap":
                return f'verit_listMap({self.expr(x["args"][0])}, {self.expr(x["args"][1])})'
            if name == "listFilter":
                return f'verit_listFilter({self.expr(x["args"][0])}, {self.expr(x["args"][1])})'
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
                return f'verit_len({args[0]})'
            if name == "size":
                return f'strlen({args[0]})'
            if name == "abs":
                return f'(labs({args[0]}))'
            if name == "min":
                return f'(({args[0]} < {args[1]}) ? {args[0]} : {args[1]})'
            if name == "max":
                return f'(({args[0]} > {args[1]}) ? {args[0]} : {args[1]})'
            if name == "gcd":
                return f'verit_gcd({args[0]}, {args[1]})'
            if name == "pow":
                return f'verit_pow({args[0]}, {args[1]})'
            if name == "at":
                return f'verit_at({args[0]}, {args[1]})'
            if name == "mapGet":
                return f'verit_jfield({args[0]}, {args[1]})'
            if name == "jstr":
                return f'verit_jstr({args[0]})'
            if name == "jnum":
                return f'atol({args[0]})'
            if name == "jlen":
                return f'verit_ajlen({args[0]})'
            if name == "jelem":
                return f'verit_ajelem({args[0]}, {args[1]})'
            if name == "jquote":
                return f'verit_jquote({args[0]})'
            if name == "listPush":
                return f'verit_listPush({args[0]}, {args[1]})'
            if name == "listSet":
                return f'verit_listSet({args[0]}, {args[1]}, {args[2]})'
            if name == "mapPut":
                return f'verit_mapPut({args[0]}, {args[1]}, {args[2]})' 
            if name == "str":
                if self.typeof(x["args"][0]) == "float":
                    return f'verit_strf({args[0]})'
                return f'verit_str({args[0]})'
            if name == "parseFloat":
                return f'verit_parseFloat({args[0]})'
            if name == "floor":
                return f'verit_floor({args[0]})'
            if name == "ceil":
                return f'verit_ceil({args[0]})'
            if name == "round":
                return f'verit_round({args[0]})'
            if name == "sqrt":
                return f'verit_sqrt({args[0]})'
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
                return f'((long)verit_system({args[0]}))'
            if name == "printErr":
                return f'(fprintf(stderr, "%s\\n", {args[0]}), 0L)' 
            if name == "replace":
                return f'verit_replace({args[0]}, {args[1]}, {args[2]})'
            if name == "trim":
                return f'verit_trim({args[0]})'
            if name == "toUpper":
                return f'verit_toUpper({args[0]})'
            if name == "toLower":
                return f'verit_toLower({args[0]})'
            if name == "contains":
                return f'(strstr({args[0]}, {args[1]}) != 0)'
            if name == "parseInt":
                return (f'({{ char *e; long v = strtol({args[0]}, &e, 10); '
                        f'if (*e) verit_fail("BAD_ARG", "parseInt: invalid integer", "{x.get("id", "")}"); v; }})')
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
    dispatch = ["static long verit_call1(const char *name, long a) {"]
    for f in module:
        if (len(f["params"]) == 1
                and g.ptypes.get(f["name"], ["int"])[0] in ("int", "any")
                and f.get("returns", "int") in ("int", "bool")):
            dispatch.append(f'    if (strcmp(name, "{f["name"]}") == 0) return {_cname(f["name"])}(a);')
    dispatch.append('    verit_fail("UNKNOWN_FN", "listMap/listFilter: unknown function", name);')
    dispatch.append("    return 0;")
    dispatch.append("}")
    parts.append("\n".join(dispatch))
    parts.append("")
    for f in module:
        parts.append(g.gen_fn(f))
        parts.append("")
    if any(f["name"] == "main" for f in module):
        parts.append("int main(int argc, char **argv) {\n  verit_argc_g = argc;\n  verit_argv_g = argv;\n  return (int)verit_main();\n}")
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
