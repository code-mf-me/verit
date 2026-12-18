"""verit CLI: check | build | run | ast | show | prove.

  verit check <file.verit>            parse + static check, structured errors
  verit ast   <file.verit>            print canonical JSON AST
  verit show  <file.verit>            print surface projection of the AST
  verit build <file.verit> -o <out>   compile to a native Linux binary
  verit run   <file.verit>            compile to a temp binary and execute
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

from . import __version__, interp, render
from .checker import check_module
from .codegen import compile_native
from .errors import VeritError
from .parser import parse_file


def _load(path: str) -> dict:
    return parse_file(path)


def _fail(err: VeritError) -> int:
    print(err.to_json(), file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="verit", description="Verit language toolchain (Linux)")
    ap.add_argument("--version", action="version", version=f"verit {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "ast", "show", "run", "prove"):
        p = sub.add_parser(name)
        p.add_argument("file")
    p = sub.add_parser("build")
    p.add_argument("file")
    p.add_argument("-o", "--out", required=True)
    args = ap.parse_args(argv)

    try:
        fn = _load(args.file)
    except VeritError as e:
        return _fail(e)
    except OSError as e:
        print(json.dumps({"code": "IO_ERROR", "message": str(e)}), file=sys.stderr)
        return 1

    if args.cmd == "ast":
        from .ast import to_json
        print("[" + ",\n".join(to_json(f) for f in fn) + "]")
        return 0
    if args.cmd == "show":
        sys.stdout.write("\n".join(render.render_program(f) for f in fn))
        return 0
    if args.cmd == "check":
        errors = check_module(fn)
        if errors:
            for e in errors:
                print(json.dumps(e, sort_keys=True), file=sys.stderr)
            return 1
        print("ok")
        return 0
    if args.cmd == "build":
        errors = check_module(fn)
        if errors:
            for e in errors:
                print(json.dumps(e, sort_keys=True), file=sys.stderr)
            return 1
        try:
            compile_native(fn, args.out)
        except VeritError as e:
            return _fail(e)
        return 0
    if args.cmd == "prove":
        errors = check_module(fn)
        if errors:
            for e in errors:
                print(json.dumps(e, sort_keys=True), file=sys.stderr)
            return 1
        from .prove import prove_module
        try:
            results = prove_module(fn)
        except VeritError as e:
            return _fail(e)
        bad = 0
        for r in results:
            if r["status"] == "proven":
                print(f"PROVEN {r['name']}")
            elif r["status"] == "counterexample":
                bad += 1
                print(json.dumps({"code": "ENSURES_FAIL", "message": f"contract of {r['name']} violated",
                                  "counterexample": r["detail"]}, sort_keys=True), file=sys.stderr)
            else:
                print(f"SKIP {r['name']} ({r.get('detail', '')})")
        return 1 if bad else 0
    if args.cmd == "run":
        errors = check_module(fn)
        if errors:
            for e in errors:
                print(json.dumps(e, sort_keys=True), file=sys.stderr)
            return 1
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "prog")
            try:
                compile_native(fn, out)
            except VeritError as e:
                return _fail(e)
            r = subprocess.run([out])
            return r.returncode
    return 2


if __name__ == "__main__":
    sys.exit(main())
