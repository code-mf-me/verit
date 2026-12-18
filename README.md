# Verit

Verification-first programming language: the canonical store is a typed AST
(not text), semantics are verification-first (contracts checked at run time
now, symbolically later), and human-readable source is a rendered projection.

## Status

Early implementation (Linux):

- `cli.verit` — the entire toolchain written in verit: s-expression parser,
  canonical JSON AST, static checker with type inference, tree-walking
  interpreter, and a C codegen that produces native Linux binaries via `cc`.
- `bin/verit` — CLI wrapper: `check`, `ast`, `show`, `build`, `run`, `test`.
  Bootstraps `dist/verit` on first use.
- `examples/` — hello world, terminal echo, file-based word count.
- `docs/getting-started.md` — full hello-world instructions.

## Install (Linux x86-64)

Download the standalone binary from the [latest release](https://github.com/code-mf-me/verit/releases/latest):

```bash
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/verit-linux-x86_64
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/SHA256SUMS
sha256sum -c SHA256SUMS
chmod +x verit-linux-x86_64
./verit-linux-x86_64 --version
```

`verit build` and `verit run` still need a C toolchain (`cc`) on the machine;
`check`, `ast`, and `show` work with the binary alone.

Windows x86-64: download `verit-windows-x86_64.exe` from the same release
(cross-compiled with mingw-w64); `build`/`run` there need a Windows C toolchain.

## Quickstart

From a repo checkout:

```bash
bin/verit run examples/hello/hello.verit     # hello, world
bin/verit build examples/hello/hello.verit -o hello && ./hello
```

The first invocation downloads the latest release binary to bootstrap
`dist/verit`, then builds the toolchain from `cli.verit`. After that,
`dist/verit` is fully self-hosted — no external dependencies beyond a C
compiler for `build`/`run`.

With the downloaded binary, replace `bin/verit` with `./verit-linux-x86_64`.

See [docs/getting-started.md](docs/getting-started.md) for the full walkthrough.

## Native binary (self-hosted, zero dependencies)

`cli.verit` is the whole toolchain written in verit. The build bootstraps
from the latest release binary, then the binary rebuilds itself and compiles
any verit program:

```bash
make                # download release binary -> build cli.verit -> dist/verit
make selfhost       # dist/verit build cli.verit  ->  rebuilds itself natively
make examples       # compile the examples with the native binary
./dist/verit build examples/hello/hello.verit -o hello && ./hello
```

Distribute `dist/verit` + a C compiler (`cc`): anyone can then compile and
run verit programs with `verit build prog.verit -o prog`.

## Language sketch

```lisp
(def main ()
  (requires true)
  (ensures (= ret 0))
  (print "hello, world")
  0)
```

- values: ints, bools, strings, floats (C `double`; `3.14`-style literals, int promotes to float in arithmetic/comparisons; `%` stays int-only)
- arithmetic `(+ - * / %)` and bitwise `(& | ^ ~ << >>)` (int-only; shifts with negative count fail with `BAD_ARG`) (integer division truncates toward zero; `/ 0` and `% 0` fail with `DIV_ZERO`), comparisons, `(and or not)` (both short-circuit: the right operand is only evaluated when needed — the interp skips it and codegen emits C `&&`/`||`), `(if c t e)`, multi-way `(cond (test body ...) ... (else body ...))` (first matching clause wins; no match without `else` fails with `NO_MATCH`), `(let x v body ...)`, value matching `(match expr (pattern body ...) ... (else body ...))` (int/string/bool literals; no match without `else` fails with `NO_MATCH`)
- recursion by function name
- effects: `print`, `readLine`, `readFile`, `writeFile`; string builtins `len`, `at`, `str`, `trim`, `toUpper`, `toLower`, `contains`, `parseInt`
- numeric builtins: `abs`, `min`, `max`, `gcd`, `pow` (int, truncating; `pow` with negative exponent fails with `BAD_ARG`)
- float builtins: `parseFloat`, `floor`, `ceil`, `round`, `sqrt` (float in/out); `str` formats floats with `%g`
- contracts: `(requires ...)` / `(ensures ...)` with `ret` = return value
- list iteration: `(for x list body ...)` binds each element (as a JSON string) and returns the last body value (`0` for empty lists); `(fold x init list body ...)` threads an `acc` accumulator; `(listMap "fn" list)` / `(listFilter "fn" list)` apply a 1-arg int/bool function by name
- recoverable errors: `(try e (catch err body))` catches runtime failures (e.g. `DIV_ZERO`, `IO_ERROR`) and binds `err` to the error code string; body and handler must have the same type
- symbolic contracts: `verit prove <file.verit>` falls back to a runtime `run` in the self-hosted binary
- modules: a top-level `(import "path.verit")` form loads another file (resolved relative to the importing file, `/`-absolute paths allowed); imported defs are merged before local defs; a circular import fails with `IMPORT_CYCLE`, a missing file with `IO_ERROR`, and an imported module must not define `main` (`BAD_IMPORT`)

## Tests

```bash
make test          # verit-native suite: dist/verit test tests/tests.verit (107 checks)
```

(`code-mf-me/veritlang-test` is reserved for experiment/evaluation harnesses,
not for tests of this code.)
