"""Tests for the Verit toolchain (this repo). Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIT = os.path.join(REPO, "bin", "verit")
EXAMPLES = os.path.join(REPO, "examples")


def run_verit(*args, cwd=None, stdin=None):
    return subprocess.run([sys.executable, VERIT, *args], capture_output=True, text=True, cwd=cwd, input=stdin)


class TestVeritToolchain(unittest.TestCase):
    def test_version(self):
        r = run_verit("--version")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("verit", r.stdout)

    def test_check_examples(self):
        for name in ("hello", "echo", "wordcount"):
            with self.subTest(example=name):
                r = run_verit("check", os.path.join(EXAMPLES, name, f"{name}.verit"))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("ok", r.stdout)

    def test_hello_run(self):
        r = run_verit("run", os.path.join(EXAMPLES, "hello", "hello.verit"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "hello, world\n")

    def test_echo_run(self):
        r = run_verit("run", os.path.join(EXAMPLES, "echo", "echo.verit"), stdin="foo\nbar\n\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "foo\nbar\n")

    def test_wordcount_run(self):
        r = run_verit("run", os.path.join(EXAMPLES, "wordcount", "wordcount.verit"),
                      cwd=os.path.join(EXAMPLES, "wordcount"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "words: 5\n")

    def test_listmap_build_and_run_native(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "listmap")
            r = run_verit("build", os.path.join(EXAMPLES, "listmap.verit"), "-o", out)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "3\n1\n3\nhello\n42\n3\ny\n0\n")

    def test_build_native_elf(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "hello")
            r = run_verit("build", os.path.join(EXAMPLES, "hello", "hello.verit"), "-o", out)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(out, "rb") as f:
                self.assertEqual(f.read(4), b"\x7fELF")
            r = subprocess.run([out], capture_output=True, text=True)
            self.assertEqual(r.stdout, "hello, world\n")

    def test_ast_is_canonical_json(self):
        r = run_verit("ast", os.path.join(EXAMPLES, "hello", "hello.verit"))
        self.assertEqual(r.returncode, 0, r.stderr)
        node = json.loads(r.stdout)
        self.assertEqual(node[0]["kind"], "fun")
        self.assertNotIn("id", node[0])

    def test_show_roundtrip_checks(self):
        r = run_verit("show", os.path.join(EXAMPLES, "hello", "hello.verit"))
        self.assertEqual(r.returncode, 0, r.stderr)
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(r.stdout)
            path = f.name
        try:
            r2 = run_verit("check", path)
            self.assertEqual(r2.returncode, 0, r2.stderr)
        finally:
            os.unlink(path)

    def test_structured_error_on_bad_program(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write("(def main () (requires true) (ensures true) (print x))")
            path = f.name
        try:
            r = run_verit("check", path)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "UNBOUND_VAR")
            self.assertIn("node", err)
        finally:
            os.unlink(path)

    def test_numeric_builtins(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(let a (print (str (abs (- 0 5)))) '
                '(let b (print (str (min 3 7))) '
                '(let c (print (str (max 3 7))) '
                '(let d (print (str (gcd 12 18))) '
                '(let e (print (str (pow 2 10))) 0))))))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "5\n3\n7\n6\n1024\n")
        finally:
            os.unlink(path)

    def test_string_builtins(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(let a (print (trim "  hi  ")) '
                '(let b (print (toUpper "aBc")) '
                '(let c (print (toLower "AbC")) '
                '(let d (if (contains "hello" "ell") (print "1") (print "0")) '
                '(let e (print (str (parseInt "42"))) 0))))))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "hi\nABC\nabc\n1\n42\n")
        finally:
            os.unlink(path)

    def test_string_ordering_comparisons(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(let a (if (< "abc" "abd") (print "lt") (print "no")) '
                '(let b (if (<= "abc" "abc") (print "le") (print "no")) '
                '(let c (if (> "b" "a") (print "gt") (print "no")) '
                '(let d (if (>= "a" "b") (print "bad") (print "ge")) '
                '(let e (if (< 1 2) (print "num") (print "no")) 0))))))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "lt\nle\ngt\nge\nnum\n")
        finally:
            os.unlink(path)

    def test_try_catch_recovers_runtime_errors(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(let a (print (str (try (/ 10 2) (catch e 0)))) '
                '(let b (print (str (try (/ 1 0) (catch e 0)))) '
                '(let c (print (str (try (/ 1 0) (catch e (if (= e "DIV_ZERO") 42 0))))) '
                '(let d (print (str (try (try (/ 1 0) (catch e (/ 10 0))) (catch e 7)))) '
                '(let f (print (try (readFile "/nonexistent-xyz") (catch e "fallback"))) 0))))))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "5\n0\n42\n7\nfallback\n")
        finally:
            os.unlink(path)

    def test_try_catch_type_mismatch_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write('(def main () (requires true) (ensures (= ret 0)) (try (/ 1 0) (catch e "x")))')
            path = f.name
        try:
            r = run_verit("check", path)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("TYPE_MISMATCH", r.stderr)
        finally:
            os.unlink(path)

    def test_list_iteration_for_fold_map_filter(self):
        prog = ('(def double (x) (returns int) (requires true) (ensures true) (* x 2)) '
                '(def isbig (x) (returns bool) (requires true) (ensures true) (> x 2)) '
                '(def main () (requires true) (ensures (= ret 0)) '
                '(let a (print (listMap "double" (list 1 2 3))) '
                '(let b (print (listFilter "isbig" (list 1 2 3 4))) '
                '(let c (print (str (for i (list 1 2 3) (+ (parseInt i) 1)))) '
                '(let d (print (str (fold x 0 (list 1 2 3 4) (+ acc (parseInt x))))) 0)))))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "[2,4,6]\n[3,4]\n4\n10\n")
        finally:
            os.unlink(path)

    def test_for_empty_list_returns_zero(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write('(def main () (requires true) (ensures (= ret 0)) (print (str (for i (list ) 5))))')
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "0\n")
        finally:
            os.unlink(path)

    def test_float_type_and_builtins(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(print (str (+ 1.5 2.25))) '
                '(print (str (/ 7.0 2.0))) '
                '(print (str (* 2 3.5))) '
                '(print (if (< 1.5 2) "lt-ok" "lt-bad")) '
                '(print (if (= 2.0 2) "eq-ok" "eq-bad")) '
                '(print (str (floor 3.7))) '
                '(print (str (ceil 3.2))) '
                '(print (str (round 3.5))) '
                '(print (str (sqrt 16.0))) '
                '(print (str (parseFloat "2.5"))) '
                '(print (str (- 0.5 1.25))) '
                '0)')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "3.75\n3.5\n7\nlt-ok\neq-ok\n3\n4\n4\n4\n2.5\n-0.75\n")
        finally:
            os.unlink(path)

    def test_float_mod_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write('(def main () (requires true) (ensures (= ret 0)) (% 1.5 1.0))')
            path = f.name
        try:
            r = run_verit("check", path)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("TYPE_MISMATCH", r.stderr)
        finally:
            os.unlink(path)

    def test_bitwise_operators(self):
        prog = ('(def main () (requires true) (ensures (= ret 0)) '
                '(print (str (& 12 10))) '
                '(print (str (| 12 10))) '
                '(print (str (^ 12 10))) '
                '(print (str (~ 5))) '
                '(print (str (<< 1 4))) '
                '(print (str (>> 255 4))) '
                '(print (str (>> (- 0 16) 2))) '
                '0)')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "8\n14\n6\n-6\n16\n15\n-4\n")
        finally:
            os.unlink(path)

    def test_bitwise_rejects_floats(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write('(def main () (requires true) (ensures (= ret 0)) (& 1.5 1))')
            path = f.name
        try:
            r = run_verit("check", path)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("TYPE_MISMATCH", r.stderr)
        finally:
            os.unlink(path)

    def test_contract_violation_at_runtime(self):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write('(def main () (requires true) (ensures (= ret 1)) 0)')
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "ENSURES_FAIL")
        finally:
            os.unlink(path)

    def _write(self, d, name, content):
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write(content)
        return p

    def test_import_module(self):
        with tempfile.TemporaryDirectory() as d:
            self._write(d, "lib.verit",
                        '(def double (x) (returns int) (requires true) (ensures true) (* x 2))\n')
            main = self._write(d, "main.verit",
                               '(import "lib.verit")\n'
                               '(def main () (requires true) (ensures (= ret 0)) '
                               '(print (str (+ (double 5) (triple 2)))) 0)\n'
                               '(def triple (x) (returns int) (requires true) (ensures true) (* x 3))\n')
            r = run_verit("run", main)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "16\n")

    def test_import_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            main = self._write(d, "main.verit",
                               '(import "nope-xyz.verit")\n'
                               '(def main () (requires true) (ensures (= ret 0)) 0)\n')
            r = run_verit("run", main)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "IO_ERROR")

    def test_import_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            a = self._write(d, "a.verit",
                            '(import "b.verit")\n(def main () (requires true) (ensures (= ret 0)) 0)\n')
            self._write(d, "b.verit",
                        '(import "a.verit")\n(def b () (returns int) (requires true) (ensures true) 1)\n')
            r = run_verit("run", a)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "IMPORT_CYCLE")

    def test_import_in_subdirectory(self):
        with tempfile.TemporaryDirectory() as d:
            sub = os.path.join(d, "sub")
            os.mkdir(sub)
            self._write(sub, "util.verit",
                        '(def inc (x) (returns int) (requires true) (ensures true) (+ x 1))\n')
            main = self._write(d, "main.verit",
                               '(import "sub/util.verit")\n'
                               '(def main () (requires true) (ensures (= ret 0)) '
                               '(print (str (inc 41))) 0)\n')
            r = run_verit("run", main)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "42\n")

    def _prove(self, prog):
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            return run_verit("prove", path)
        finally:
            os.unlink(path)

    @unittest.skipUnless(__import__("verit.prove", fromlist=["HAVE_Z3"]).HAVE_Z3, "z3 not installed")
    def test_prove_valid_contract(self):
        r = self._prove('(def double (x) (returns int) (requires (>= x 0)) (ensures (= ret (* 2 x))) (* x 2))\n'
                        '(def main () (requires true) (ensures (= ret 0)) 0)\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("PROVEN double", r.stdout)

    @unittest.skipUnless(__import__("verit.prove", fromlist=["HAVE_Z3"]).HAVE_Z3, "z3 not installed")
    def test_prove_counterexample(self):
        r = self._prove('(def clamp (x) (returns int) (requires true) (ensures (and (>= ret 0) (<= ret 10))) (if (< x 0) 0 x))\n'
                        '(def main () (requires true) (ensures (= ret 0)) 0)\n')
        self.assertEqual(r.returncode, 1)
        err = json.loads(r.stderr.strip().splitlines()[0])
        self.assertEqual(err["code"], "ENSURES_FAIL")
        self.assertEqual(err["counterexample"], {"x": 11})

    @unittest.skipUnless(__import__("verit.prove", fromlist=["HAVE_Z3"]).HAVE_Z3, "z3 not installed")
    def test_prove_recursive_falls_back(self):
        r = self._prove('(def fact (n) (returns int) (requires (>= n 0)) (ensures (> ret 0)) (if (< n 2) 1 (* n (fact (- n 1)))))\n'
                        '(def main () (requires true) (ensures (= ret 0)) 0)\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SKIP fact", r.stdout)

    def test_cond_branches(self):
        prog = ('(def classify (x) (returns int) (requires true) (ensures true) '
                '(cond ((< x 0) (- 0 1)) ((= x 0) 0) (else 1))) '
                '(def main () (requires true) (ensures (= ret 0)) '
                '(print (str (classify (- 0 5)))) (print (str (classify 0))) (print (str (classify 7))) 0)')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "-1\n0\n1\n")
        finally:
            os.unlink(path)

    def test_cond_no_match_runtime_error(self):
        prog = ('(def f (x) (returns int) (requires true) (ensures true) (cond ((< x 0) 1))) '
                '(def main () (requires true) (ensures (= ret 0)) (f 5))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "NO_MATCH")
        finally:
            os.unlink(path)

    def test_cond_branch_type_mismatch_rejected(self):
        prog = ('(def f (x) (returns int) (requires true) (ensures true) (cond ((< x 0) 1) (else "s"))) '
                '(def main () (requires true) (ensures (= ret 0)) 0)')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("check", path)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("TYPE_MISMATCH", r.stderr)
        finally:
            os.unlink(path)

    def test_match_values(self):
        prog = ('(def grade (x) (returns int) (requires true) (ensures true) (match x (1 100) (2 200) (else 0))) '
                '(def name-of (s) (returns string) (requires true) (ensures true) (match s ("alice" "Alice") (else "anon"))) '
                '(def main () (requires true) (ensures (= ret 0)) '
                '(print (str (grade 2))) (print (str (grade 9))) (print (name-of "alice")) (print (name-of "eve")) 0)')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "200\n0\nAlice\nanon\n")
        finally:
            os.unlink(path)

    def test_match_no_match_runtime_error(self):
        prog = ('(def f (x) (returns int) (requires true) (ensures true) (match x (1 5))) '
                '(def main () (requires true) (ensures (= ret 0)) (f 2))')
        with tempfile.NamedTemporaryFile("w", suffix=".verit", delete=False) as f:
            f.write(prog)
            path = f.name
        try:
            r = run_verit("run", path)
            self.assertEqual(r.returncode, 1)
            err = json.loads(r.stderr.strip().splitlines()[0])
            self.assertEqual(err["code"], "NO_MATCH")
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
