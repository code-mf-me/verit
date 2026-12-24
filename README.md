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
- `docs/threat-model.md` — what `verit prove` trusts (Z3, parser → canonical AST, SMT translation), what is runtime-checked only, and the environment assumptions; inspired by Rattle's stated trusted base.
- `skills/` — agent skills (Agent Skills format) teaching the `doc` → `slice` → edit → `check` loop; see `skills/README.md` and the design in `docs/agent-surface.md`.

## Install (Linux x86-64)

Download the standalone binary from the [latest release](https://github.com/code-mf-me/verit/releases/latest) — no Python required:

```bash
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/verit-linux-x86_64
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/SHA256SUMS
sha256sum -c SHA256SUMS
chmod +x verit-linux-x86_64
./verit-linux-x86_64 --version
```

To refresh an installed binary to the latest release later:

```bash
./verit-linux-x86_64 --update   # downloads the latest release and replaces itself
```

Set `VERIT_UPDATE_URL` to override the download URL (defaults to the latest release).

`verit build` and `verit run` still need a C toolchain (`cc`) on the machine;
`check`, `ast`, and `show` work with the binary alone.

Windows x86-64: download `verit-windows-x86_64.exe` from the same release
(cross-compiled with mingw-w64); `build`/`run` there need a Windows C toolchain.

## Quickstart

From a repo checkout (Python 3.12+):

```bash
bin/verit run examples/hello/hello.verit     # hello, world
bin/verit build examples/hello/hello.verit -o hello && ./hello
```

With the downloaded binary, replace `bin/verit` with `./verit-linux-x86_64`.

See [docs/getting-started.md](docs/getting-started.md) for the full walkthrough.

## Native binary (dogfooded, no Python at run time)

`cli.verit` is the whole toolchain written in verit. One Python bootstrap
builds the first native binary; after that the binary rebuilds itself and
compiles any verit program — Python is no longer needed:

```bash
make                # python3 bin/verit build cli.verit -o dist/verit (one-time bootstrap)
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
- arithmetic `(+ - * / %)` and bitwise `(& | ^ ~ << >>)` (int-only; shifts with negative count fail with `BAD_ARG`) (integer division truncates toward zero; `/ 0` and `% 0` fail with `DIV_ZERO`; int `+`/`-`/`*` detect wraparound and fail with `INT_OVERFLOW` instead of silently wrapping), comparisons, `(and or not)` (both short-circuit: the right operand is only evaluated when needed — the interp skips it and codegen emits C `&&`/`||`), `(if c t e)`, multi-way `(cond (test body ...) ... (else body ...))` (first matching clause wins; no match without `else` fails with `NO_MATCH`), `(let x v body ...)`, value matching `(match expr (pattern body ...) ... (else body ...))` (int/string/bool literals; no match without `else` fails with `NO_MATCH`), early exit `(return expr)` from a def, and `(when c body ...)` / `(unless c body ...)` sugar
- recursion by function name
- effects: `print`, `readLine`, `readFile`, `writeFile`, `appendFile`, `fileExists`, `deleteFile`, `readDir` (sorted entry names as a list, fails `IO_ERROR` on a missing directory), `getEnv` (returns `null` when unset), `exit(code)`; string builtins `len`, `at`, `str`, `trim`, `toUpper`, `toLower`, `contains`, `parseInt` (fails with `BAD_ARG` on non-integer input), `format`, `repeatStr`, `padStart`/`padEnd`, `toHex`/`toOct`/`toBin`
- numeric builtins: `abs`, `min`, `max`, `gcd`, `pow` (int, truncating; `pow` with negative exponent fails with `BAD_ARG`)
- float builtins: `parseFloat`, `floor`, `ceil`, `round`, `sqrt`, `fpow`, `log` (fails with `BAD_ARG` on non-positive input), `exp` (float in/out); `str` formats floats with `%g`; `%` also works on floats (fmod semantics: result has the sign of the dividend); `verit build` links libm (`cc ... -lm`)
- string formatting/transforms: `(format "{0}..." (list a b ...))` substitutes `{i}` with the i-th list element (strings unquoted); `(repeatStr s n)`, `(padStart s n pad)` / `(padEnd s n pad)` (pad repeated/truncated to reach length `n`), `(toHex n)` / `(toOct n)` / `(toBin n)` (lowercase digits, `-` sign for negatives)
- contracts: `(requires ...)` / `(ensures ...)` with `ret` = return value
- list iteration: `(for x list body ...)` binds each element (as a JSON string) and returns the last body value (`0` for empty lists); `(fold x init list body ...)` threads an `acc` accumulator; `(listMap "fn" list)` / `(listFilter "fn" list)` apply a 1-arg int/bool function by name; list ops: `(reverse l)`, `(sort l)` (int asc), `(concat a b)`, `(take n l)`, `(drop n l)`, and `indexOf`/`contains` work on lists (exact element match, `-1`/`0` when absent) as well as strings; map ops: `(keys m)` / `(values m)` return lists; loops: `(while c body ...)` and `(repeat n body ...)` (both evaluate to `0`) with `(break)` / `(continue)` inside loop bodies; first-class functions: `(fn (x) body)` creates a 1-arg int->int/bool lambda (no closures over outer vars), `(call f arg)` invokes it, and `listMap`/`listFilter` also accept a lambda value directly
- recoverable errors: `(try e (catch err body) (finally body ...))` catches runtime failures (e.g. `DIV_ZERO`, `IO_ERROR`) and binds `err` to the error code string; the optional `finally` body runs after the body or handler completes, and also runs (before the error propagates) when the handler itself fails; `errMsg` returns the human-readable message of the caught error; body and handler must have the same type
- header-only view: `verit doc <file.verit>` prints each def's signature and `requires`/`ensures` contracts (no bodies), following imports with module sections (see `docs/agent-surface.md`).
- per-symbol view: `verit slice <file.verit> <symbol>` prints one def fully rendered (the `verit show` pretty-printer) followed by `; callees:` and one signature line per direct callee that resolves to a def in the module set (deduplicated, first-use order). Symbols are path-stable names: bare within the entry module (`count-words`) or module-qualified across imports (`slice-lib/double`). An unknown symbol fails with exit 1, listing the first available symbol IDs as a hint.
- symbol index + dependency graph: `verit surface <dir>` walks a flat directory of `.verit` files and prints, per module, a `; module <id> - <file>` header, `; imports <module>` edges, provided def signature lines (`doc` format), and deduplicated `; calls <module>/<symbol>` edges; a final `; violations` section reports `DUPLICATE_SYMBOL`, `EXPORT_PRIVATE`, and `IMPORT_MISSING` lines with a `; violations <n>` count, and the command exits 1 when any are found. Output is line-oriented and diffable; it is itself a module of the toolchain (`surface.verit`, exporting `doSurface`).
- symbolic contracts: `verit prove <file.verit>` — self-hosted in the verit toolchain (needs `z3` on PATH). Each def is translated to SMT-LIB2 (ints to `Int`, floats to `Real`) and checked with Z3: non-recursive defs get a single `PROVEN`/`COUNTEREXAMPLE` query; single-param recursive int defs get 1-induction with a decreasing-measure check (`PROVEN (k-induction)`). Strings, effects, `%`, int `/`, and multi-param recursion are `SKIP`ped with a reason and stay runtime-checked. Exit code is the number of failed defs.
- modules: a top-level `(import "path.verit")` form loads another file (resolved relative to the importing file, `/`-absolute paths allowed); imported defs are merged before local defs; a circular import fails with `IMPORT_CYCLE`, a missing file with `IO_ERROR`, and an imported module must not define `main` (`BAD_IMPORT`)
- self-hosted toolchain layout: `cli.verit` (the driver: commands, doc/slice views, update, `main`) imports six phase modules — `reader.verit` (tokenizer, JSON helpers, reader, import/provide scanner, module loader), `render.verit` (AST pretty-printer + callee collector), `check.verit` (type inference, static checker, export-visibility pre-pass), `cgen.verit` (C code generator), `prove.verit` (Z3 contract prover), `surface.verit` (symbol index + cross-module graph) — each exporting its surface via `(provide ...)` (see `docs/agent-surface.md`). CI rebuilds the binary twice: bootstrap from the latest release, then `make selfhost` from the split sources.
- provide forms may be qualified — `(reader-provide jescQ ...)` is treated identically to `(provide jescQ ...)`; the qualifier keeps the form's compiled symbol unique per module, which lets pre-`provide` bootstrap compilers build the split toolchain.
- export visibility: a top-level `(provide name ...)` form lists a module's exported defs; a module without `provide` exports everything (backward compatible). `verit check` fails with `EXPORT_PRIVATE: <name> is not exported by <module>` when a def references another module's un-provided def; `verit doc` lists only exported defs for imported modules (the entry file sees all), and `verit slice` refuses private cross-module symbols with the same error (see `docs/agent-surface.md`).

## Tests

```bash
make test          # both suites below
make test-py       # Python unittest suite (tests the Python toolchain)
make test-verit    # verit-native suite: dist/verit test tests/tests.verit (185 checks)
```

(`code-mf-me/veritlang-test` is reserved for experiment/evaluation harnesses,
not for tests of this code.)

## License

MIT — see [LICENSE](LICENSE).
