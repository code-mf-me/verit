# Verit — Hello World (Linux)

Full instructions to go from zero to a running Verit program on Linux.

## 1. Prerequisites

- Linux on x86-64
- A C toolchain (`cc`, e.g. gcc or clang) — used to produce the native binary
- `curl` — used to download the bootstrap binary on first build

## 2. Get the toolchain

Either download the standalone binary from the
[latest release](https://github.com/code-mf-me/verit/releases/latest):

```bash
curl -LO https://github.com/code-mf-me/verit/releases/latest/download/verit-linux-x86_64
sha256sum -c <(curl -fsSL https://github.com/code-mf-me/verit/releases/latest/download/SHA256SUMS)
chmod +x verit-linux-x86_64
```

or clone the repo and use the CLI wrapper:

```bash
git clone https://github.com/code-mf-me/verit.git
cd verit
```

The CLI is `bin/verit` in a checkout, or `verit-linux-x86_64` from a release.
On first use, `bin/verit` downloads the latest release binary to bootstrap
`dist/verit`, then builds the toolchain from `cli.verit`.

## 3. Write your first program

Create `hello.verit` (also available as [`examples/hello/hello.verit`](../examples/hello/hello.verit)):

```lisp
(def main ()
  (requires true)
  (ensures (= ret 0))
  (print "hello, world")
  0)
```

A program is one or more `(def name (params) (requires ...) (ensures ...) body ...)`
forms. `requires`/`ensures` are contracts checked at run time; `ret` in
`ensures` refers to the value of the last body expression. Terminal I/O and
file operations are built-in effects: `print`, `readLine`, `readFile`,
`writeFile`.

## 4. Check it

```bash
bin/verit check hello.verit
# -> ok
```

Errors are structured JSON on stderr, e.g.
`{"code": "UNBOUND_VAR", "message": "unknown identifier 'x'", "node": "n-..."}`.

## 5. Run it (interpreted via a temp native build)

```bash
bin/verit run hello.verit
# -> hello, world
```

## 6. Compile a native Linux binary

```bash
bin/verit build hello.verit -o hello
./hello
# -> hello, world
```

`bin/verit build` lowers the canonical AST to C and invokes `cc`, producing a
native x86-64 ELF executable.

## 7. Inspect the canonical form

The store of record is the typed JSON AST; surface text is a projection:

```bash
bin/verit ast hello.verit    # canonical JSON AST
bin/verit show hello.verit   # surface s-expr rendered back from the AST
```

## 8. Next steps

- [`examples/echo`](../examples/echo) — terminal I/O (stdin loop)
- [`examples/wordcount`](../examples/wordcount) — file input + string processing
- See the issues in this repo for the roadmap (symbolic contract checking, modules)
