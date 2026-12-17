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

## Install (Linux x86-64)

Download the standalone binary from the [latest release](https://github.com/code-mf-me/verit/releases/latest) — no Python required:

```bash
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/verit-linux-x86_64
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/SHA256SUMS
sha256sum -c SHA256SUMS
chmod +x verit-linux-x86_64
./verit-linux-x86_64 --version
```

`verit build` and `verit run` still need a C toolchain (`cc`) on the machine;
`check`, `ast`, and `show` work with the binary alone.

## Quickstart

From a repo checkout (Python 3.12+):

```bash
bin/verit run examples/hello/hello.verit     # hello, world
bin/verit build examples/hello/hello.verit -o hello && ./hello
```

With the downloaded binary, replace `bin/verit` with `./verit-linux-x86_64`.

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
