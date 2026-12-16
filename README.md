# Verit

Verification-first programming language: the canonical store is a typed AST
(not text), semantics are verification-first (contracts checked at run time
now, symbolically later), and human-readable source is a rendered projection.

## Status

Early implementation (Linux):

- `verit/` — toolchain: s-expression parser, canonical JSON AST, static
  checker with type inference, tree-walking interpreter, and a C codegen
  that produces native Linux binaries via `cc`.
- `bin/verit` — CLI: `check`, `ast`, `show`, `build`, `run`.
- `examples/` — hello world, terminal echo, file-based word count.
- `docs/getting-started.md` — full hello-world instructions.

## Quickstart

```bash
bin/verit run examples/hello/hello.verit     # hello, world
bin/verit build examples/hello/hello.verit -o hello && ./hello
```

See [docs/getting-started.md](docs/getting-started.md) for the full walkthrough.

## Language sketch

```lisp
(def main ()
  (requires true)
  (ensures (= ret 0))
  (print "hello, world")
  0)
```

- values: ints, bools, strings
- arithmetic `(+ - * %)`, comparisons, `(and or not)`, `(if c t e)`, `(let x v body ...)`
- recursion by function name
- effects: `print`, `readLine`, `readFile`, `writeFile`; string builtins `len`, `at`, `str`
- contracts: `(requires ...)` / `(ensures ...)` with `ret` = return value

## Tests

```bash
python3 -m unittest discover -s tests
```

(`code-mf-me/veritlang-test` is reserved for experiment/evaluation harnesses,
not for tests of this code.)
