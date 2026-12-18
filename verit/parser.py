"""Verit surface parser: s-expressions -> canonical AST.

Grammar:
    module  := (def NAME (P1 P2 ...) (requires e ...) (ensures e ...) e e ...) ...
    e       := NUM | true | false | "string" | NAME
             | (OP e e)        OP in + - * % < <= > >= = !=
             | (and e e) | (or e e) | (not e)
             | (if e e e)
             | (let NAME e e)
             | (try e (catch NAME e))
             | (for NAME e e ...)
             | (fold NAME e e e ...)
             | (NAME e ...)    application; effects: print readLine readFile writeFile
"""
from __future__ import annotations

import re

from . import ast
from .errors import VeritError

_TOKEN = re.compile(r'\s*("(?:[^"\\]|\\.)*"|\(|\)|[^\s()"]+)')


def tokenize(src: str) -> list[str]:
    pos, out = 0, []
    while pos < len(src):
        if src[pos].isspace():
            pos += 1
            continue
        if src[pos] == ";":
            while pos < len(src) and src[pos] != "\n":
                pos += 1
            continue
        m = _TOKEN.match(src, pos)
        if not m:
            raise VeritError("SYNTAX", f"unexpected character {src[pos]!r} at offset {pos}")
        out.append(m.group(1))
        pos = m.end()
    return out


def parse_program(src: str) -> dict:
    forms = parse_module(src)
    if len(forms) != 1:
        raise VeritError("SYNTAX", "expected exactly one (def ...) form")
    return forms[0]


def parse_module(src: str) -> list[dict]:
    forms = _parse_all(src)
    if not forms or any(f["kind"] != "fun" for f in forms):
        raise VeritError("SYNTAX", "expected one or more (def ...) forms")
    return forms


def _split_form_toks(toks: list[str]) -> list[list[str]]:
    forms = []
    i = 0
    while i < len(toks):
        if toks[i] != "(":
            raise VeritError("SYNTAX", f"unexpected token {toks[i]!r} at top level")
        depth = 0
        j = i
        ins = False
        esc = False
        while j < len(toks):
            t = toks[j]
            if ins:
                if esc:
                    esc = False
                elif t == "\\":
                    esc = True
                elif t == '"':
                    ins = False
            else:
                if t == '"':
                    ins = True
                elif t == "(":
                    depth += 1
                elif t == ")":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        if depth != 0:
            raise VeritError("SYNTAX", "unbalanced parens in top-level form")
        forms.append(toks[i:j + 1])
        i = j + 1
    return forms


def parse_file(path: str) -> list[dict]:
    import os
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    return parse_module_imports(src, os.path.dirname(os.path.abspath(path)), [os.path.abspath(path)])


def parse_module_imports(src: str, base_dir: str = "", _stack: list | None = None) -> list[dict]:
    """Parse a module, resolving top-level (import "path") forms by merging defs."""
    import os
    stack = list(_stack or [])
    toks = tokenize(src)
    imports: list[str] = []
    kept: list[str] = []
    for form in _split_form_toks(toks):
        if len(form) == 4 and form[0] == "(" and form[1] == "import" and form[2].startswith('"') and form[3] == ")":
            imports.append(_unescape(form[2][1:-1]))
        else:
            kept.extend(form)
    mods: list[dict] = []
    for imp in imports:
        ipath = imp if os.path.isabs(imp) else os.path.join(base_dir, imp)
        apath = os.path.abspath(ipath)
        if apath in stack:
            raise VeritError("IMPORT_CYCLE", f"circular import of {imp!r}")
        if not os.path.exists(apath):
            raise VeritError("IO_ERROR", f"cannot open import {imp!r}")
        with open(apath, "r", encoding="utf-8") as f:
            isrc = f.read()
        imods = parse_module_imports(isrc, os.path.dirname(apath), stack + [apath])
        for f in imods:
            if f["name"] == "main":
                raise VeritError("BAD_IMPORT", f"imported module {imp!r} must not define main")
        mods.extend(imods)
    local = parse_module(" ".join(kept)) if kept else []
    if not local and not mods:
        raise VeritError("SYNTAX", "expected one or more (def ...) forms")
    return mods + local


def parse_expr(src: str) -> dict:
    forms = _parse_all(src)
    if len(forms) != 1:
        raise VeritError("SYNTAX", "expected exactly one expression")
    return forms[0]


def _parse_all(src: str) -> list[dict]:
    toks = tokenize(src)
    pos = [0]
    forms = []
    while pos[0] < len(toks):
        forms.append(_read(toks, pos))
    return forms


def _read(toks: list[str], pos: list[int]) -> dict:
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "unexpected end of input")
    tok = toks[pos[0]]
    if tok == "(":
        pos[0] += 1
        if pos[0] >= len(toks):
            raise VeritError("SYNTAX", "unexpected end of input after '('")
        head = toks[pos[0]]
        pos[0] += 1
        if head == "def":
            return _read_def(toks, pos)
        if head == "cond":
            return _read_cond(toks, pos)
        if head == "match":
            return _read_match(toks, pos)
        if head == "match":
            return _read_match(toks, pos)
        args = []
        while pos[0] < len(toks) and toks[pos[0]] != ")":
            args.append(_read(toks, pos))
        if pos[0] >= len(toks):
            raise VeritError("SYNTAX", "missing ')'")
        pos[0] += 1
        return _build_form(head, args)
    if tok == ")":
        raise VeritError("SYNTAX", "unexpected ')'")
    pos[0] += 1
    return _atom(tok)


def _read_cond(toks: list[str], pos: list[int]) -> dict:
    clauses = []
    while pos[0] < len(toks) and toks[pos[0]] != ")":
        if toks[pos[0]] != "(":
            raise VeritError("SYNTAX", "cond expects (test body ...) clauses")
        start = pos[0]
        depth = 0
        while pos[0] < len(toks):
            if toks[pos[0]] == "(":
                depth += 1
            elif toks[pos[0]] == ")":
                depth -= 1
                if depth == 0:
                    break
            pos[0] += 1
        if pos[0] >= len(toks):
            raise VeritError("SYNTAX", "missing ')' in cond clause")
        clause_toks = toks[start + 1:pos[0]]
        pos[0] += 1
        cp = [0]
        test = _read(clause_toks, cp)
        if test["kind"] == "var" and test["name"] == "else":
            test = ast.boolean(True)
        body = []
        while cp[0] < len(clause_toks):
            body.append(_read(clause_toks, cp))
        if not body:
            raise VeritError("SYNTAX", "cond clause has an empty body")
        clauses.append([test, ast.begin(body)])
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "missing ')' at end of cond")
    pos[0] += 1
    if not clauses:
        raise VeritError("SYNTAX", "cond expects at least one clause")
    return ast.cond(clauses)


def _read_match(toks: list[str], pos: list[int]) -> dict:
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "incomplete match")
    e = _read(toks, pos)
    clauses = []
    while pos[0] < len(toks) and toks[pos[0]] != ")":
        if toks[pos[0]] != "(":
            raise VeritError("SYNTAX", "match expects (case pattern body ...) clauses")
        start = pos[0]
        depth = 0
        while pos[0] < len(toks):
            if toks[pos[0]] == "(":
                depth += 1
            elif toks[pos[0]] == ")":
                depth -= 1
                if depth == 0:
                    break
            pos[0] += 1
        if pos[0] >= len(toks):
            raise VeritError("SYNTAX", "missing ')' in match clause")
        clause_toks = toks[start + 1:pos[0]]
        pos[0] += 1
        cp = [0]
        pat_tok = clause_toks[cp[0]] if cp[0] < len(clause_toks) else None
        if pat_tok == "else":
            cp[0] += 1
            pat = None
        else:
            pat = _read(clause_toks, cp)
            if pat["kind"] not in ("num", "str", "float", "bool"):
                raise VeritError("SYNTAX", "match pattern must be a literal or else")
        body = []
        while cp[0] < len(clause_toks):
            body.append(_read(clause_toks, cp))
        if not body:
            raise VeritError("SYNTAX", "match clause has an empty body")
        clauses.append([pat, ast.begin(body)])
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "missing ')' at end of match")
    pos[0] += 1
    if not clauses:
        raise VeritError("SYNTAX", "match expects at least one clause")
    return ast.match(e, clauses)


def _read_match(toks: list[str], pos: list[int]) -> dict:
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "incomplete match")
    e = _read(toks, pos)
    clauses = []
    while pos[0] < len(toks) and toks[pos[0]] != ")":
        if toks[pos[0]] != "(":
            raise VeritError("SYNTAX", "match expects (case pattern body ...) clauses")
        start = pos[0]
        depth = 0
        while pos[0] < len(toks):
            if toks[pos[0]] == "(":
                depth += 1
            elif toks[pos[0]] == ")":
                depth -= 1
                if depth == 0:
                    break
            pos[0] += 1
        if pos[0] >= len(toks):
            raise VeritError("SYNTAX", "missing ')' in match clause")
        clause_toks = toks[start + 1:pos[0]]
        pos[0] += 1
        cp = [0]
        pat_tok = clause_toks[cp[0]] if cp[0] < len(clause_toks) else None
        if pat_tok == "else":
            cp[0] += 1
            pat = None
        else:
            pat = _read(clause_toks, cp)
            if pat["kind"] not in ("num", "str", "float", "bool"):
                raise VeritError("SYNTAX", "match pattern must be a literal or else")
        body = []
        while cp[0] < len(clause_toks):
            body.append(_read(clause_toks, cp))
        if not body:
            raise VeritError("SYNTAX", "match clause has an empty body")
        clauses.append([pat, ast.begin(body)])
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "missing ')' at end of match")
    pos[0] += 1
    if not clauses:
        raise VeritError("SYNTAX", "match expects at least one clause")
    return ast.match(e, clauses)


def _read_def(toks: list[str], pos: list[int]) -> dict:
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "incomplete def")
    name = toks[pos[0]]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name):
        raise VeritError("SYNTAX", f"bad function name {name!r}")
    pos[0] += 1
    if pos[0] >= len(toks) or toks[pos[0]] != "(":
        raise VeritError("SYNTAX", "expected parameter list after def name")
    pos[0] += 1
    params = []
    while pos[0] < len(toks) and toks[pos[0]] != ")":
        p = toks[pos[0]]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", p):
            raise VeritError("SYNTAX", f"bad parameter name {p!r}")
        params.append(p)
        pos[0] += 1
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "missing ')' after parameters")
    pos[0] += 1
    requires, ensures, body = [], [], []
    returns = "int"
    while pos[0] < len(toks) and toks[pos[0]] != ")":
        if toks[pos[0]] == "(" and pos[0] + 1 < len(toks) and toks[pos[0] + 1] in ("requires", "ensures", "returns"):
            kind = toks[pos[0] + 1]
            pos[0] += 2
            if kind == "returns":
                if pos[0] >= len(toks) or toks[pos[0]] not in ("int", "string", "bool"):
                    raise VeritError("SYNTAX", "returns expects int, string or bool")
                returns = toks[pos[0]]
                pos[0] += 1
                if pos[0] >= len(toks) or toks[pos[0]] != ")":
                    raise VeritError("SYNTAX", "missing ')' after returns")
                pos[0] += 1
                continue
            target = requires if kind == "requires" else ensures
            while pos[0] < len(toks) and toks[pos[0]] != ")":
                target.append(_read(toks, pos))
            if pos[0] >= len(toks):
                raise VeritError("SYNTAX", f"missing ')' after {kind}")
            pos[0] += 1
        else:
            body.append(_read(toks, pos))
    if pos[0] >= len(toks):
        raise VeritError("SYNTAX", "missing ')' at end of def")
    pos[0] += 1
    if not body:
        raise VeritError("SYNTAX", f"def {name} has an empty body")
    return ast.fun(name, params, requires, ensures, body, returns)


def _build_form(head: str, args: list[dict]) -> dict:
    if head in ast.OPS:
        if len(args) != 2:
            raise VeritError("SYNTAX", f"operator '{head}' expects 2 operands, got {len(args)}")
        return ast.binop(head, args[0], args[1])
    if head in ast.LOGIC_OPS:
        if head == "not" or head == "~":
            if len(args) != 1:
                raise VeritError("SYNTAX", f"{head} expects 1 operand")
            return ast.binop(head, args[0])
        if len(args) != 2:
            raise VeritError("SYNTAX", f"'{head}' expects 2 operands, got {len(args)}")
        return ast.binop(head, args[0], args[1])
    if head == "if":
        if len(args) != 3:
            raise VeritError("SYNTAX", f"if expects 3 operands, got {len(args)}")
        return ast.iff(args[0], args[1], args[2])
    if head == "list":
        return ast.list_(args)
    if head == "map":
        if len(args) % 2 != 0:
            raise VeritError("SYNTAX", "map expects key value pairs")
        return ast.map_([(args[i], args[i + 1]) for i in range(0, len(args), 2)])
    if head == "let":
        if len(args) < 3 or args[0]["kind"] != "var":
            raise VeritError("SYNTAX", "let expects (let NAME value body ...)")
        return ast.let(args[0]["name"], args[1], ast.begin(args[2:]))
    if head == "for":
        if len(args) < 3 or args[0]["kind"] != "var":
            raise VeritError("SYNTAX", "for expects (for NAME list body ...)")
        return ast.for_(args[0]["name"], args[1], ast.begin(args[2:]))
    if head == "fold":
        if len(args) < 4 or args[0]["kind"] != "var":
            raise VeritError("SYNTAX", "fold expects (fold NAME init list body ...)")
        return ast.fold(args[0]["name"], args[1], args[2], ast.begin(args[3:]))
    if head == "try":
        if (len(args) != 2 or args[1]["kind"] != "app" or args[1]["fn"] != "catch"
                or len(args[1]["args"]) != 2 or args[1]["args"][0]["kind"] != "var"):
            raise VeritError("SYNTAX", "try expects (try EXPR (catch NAME HANDLER))")
        return ast.try_(args[0], args[1]["args"][0]["name"], args[1]["args"][1])
    return ast.app(head, args)


def _atom(tok: str) -> dict:
    if re.fullmatch(r"-?\d+", tok):
        return ast.num(int(tok))
    if re.fullmatch(r"-?\d+\.\d+", tok):
        return ast.float_(tok)
    if tok == "true":
        return ast.boolean(True)
    if tok == "false":
        return ast.boolean(False)
    if tok.startswith('"'):
        if len(tok) < 2 or not tok.endswith('"'):
            raise VeritError("SYNTAX", "unterminated string literal")
        return ast.string(_unescape(tok[1:-1]))
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", tok):
        return ast.var(tok)
    raise VeritError("SYNTAX", f"unexpected token {tok!r}")


def _unescape(s: str) -> str:
    out, i = [], 0
    esc = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            if s[i + 1] not in esc:
                raise VeritError("SYNTAX", f"bad escape \\{s[i + 1]}")
            out.append(esc[s[i + 1]])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)
