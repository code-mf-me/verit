# Verit threat model

Verit's pitch is a language that is easy for *agents* to read, edit, and
verify. This document states plainly what is trusted, what is checked when,
and what is assumed — the discipline Anthropic's
[Rattle](https://github.com/anthropics/rattle) research preview demonstrates.
We borrow the *ideas* (explicit trusted base, honest non-goals); Rattle itself
is an unaudited research preview, so we take no correctness claims from it.

Out of scope on purpose (research-program scale, not Verit's stage):
verified compiler backends, a formal x86/Linux execution model, dependent
types / AnTT-style symbolic semantics. Verit's own toolchain is also
self-hosted and self-applied, but it is *tested*, not *proved*.

## Trusted base of `verit prove`

`verit prove <file.verit>` translates contracts to SMT-LIB2 and asks Z3.
The checks are only as good as:

1. **Z3** — external, assumed correct for the queries we emit.
2. **The parser → canonical AST step** — symbolic checks run on the
   canonical AST (deterministic node ids: `["fun", name, params, [req],
   [ens], [body], rett]`), never on surface text, so formatting cannot
   change what is checked.
3. **The SMT translation** — for the constructs it handles: non-recursive
   int/float defs (ints to `Int`, floats to `Real`) get a single
   `PROVEN`/`COUNTEREXAMPLE` query; single-param recursive int defs get
   1-induction with a decreasing-measure check (`PROVEN (k-induction)`).

Everything else is explicitly `SKIP`ped with a machine-readable reason and
stays runtime-checked (below).

## Runtime-checked only: what `prove` skips

| Skip reason | Trigger | Why it is not symbolic yet |
| --- | --- | --- |
| `SKIP:ret-type` | def return type is not `int`/`float` (string, bool, any) | no SMT encoding of those types |
| `SKIP:param-type` | a param is not `int`/`float` | same |
| `SKIP:empty-body` | def body is empty | nothing to check |
| `SKIP:unsupported` | any function call (every builtin: strings, `exec`, file I/O, `print`, …) or a bitwise op (`~ & \| ^ << >>`) | effects and uninterpreted functions are out of the symbolic fragment |
| `SKIP:mod` | `%` in an int/float def | SMT-LIB2 `mod` mismatch with C semantics |
| `SKIP:int-div` | int `/` | SMT division vs C truncation semantics |
| `SKIP:rec-args` | recursion with more than one param | only 1-induction for single-param recursion is implemented |
| `SKIP:rec-float` | recursion whose (single) param is float | measure/induction only over `Int` |

The runtime fallback is real, not best-effort: `cgen` emits a
`requires`/`ensures` check at every call site and def return
(`REQUIRES_FAIL` / `ENSURES_FAIL`), and runtime failures raise structured
errors (`verit_fail`) with an error-code string.

## Codegen is not proven

`verit build` emits C and compiles it with the system `cc`. The C backend,
the C compiler, and the produced native code are **tested, not proved** —
the same stance Rattle takes for its x86/Linux model. The contract
discipline above is the only guarantee that carries into native binaries.

## Environment assumptions

Mirroring Rattle's list, Verit assumes:

- **OS syscalls behave**: `readFile`/`writeFile`/`readDir`/`exec` do what the
  platform says; no bit-rot, no lying filesystems.
- **No hostile build files**: a `.verit` program is *code* — `exec` runs
  shell commands at build/run time, so building untrusted sources is
  equivalent to executing them. Do not `build`/`run` untrusted `.verit` files.
- **No forged caches**: verit has no cache and no hidden state — every view
  (`doc`, `slice`, `surface`, `check`, `prove`) is derived from the source
  files alone. A future cache would need its own integrity story.
- **Bootstrap chain**: CI and `make` bootstrap from the latest release
  binary, then rebuild the toolchain from the split sources
  (`make selfhost`). A compromised release binary would compromise
  everything built from it; release binaries are the trust root of the chain.

## Where the agent workflow is specified

The agent-facing surface (`doc` → `slice` → edit → `check`), symbol IDs,
and generation rules are specified once, in
[docs/agent-surface.md](agent-surface.md). The packaged skill for agents
lives in [`skills/`](../skills/); the two cross-reference each other.
