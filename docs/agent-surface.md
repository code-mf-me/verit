# Agent-facing surface design

Verit's pitch is a language that is easy for *agents* to read and edit. The
flagship artifact, `cli.verit`, is a single ~900-line / ~195-def file - exactly
the shape that overflows a context window. This document pins down the
agent-facing surface before any implementation:

- the **manifest** - the single index entry point,
- **`verit doc`** - the header-only view (signatures + contracts, no bodies),
- **`verit slice`** - the per-symbol view (one def + direct callee signatures),
- **module visibility** - what `import` exposes today and the `provide` rule,
- **generation rules** - how agent-produced text re-enters the toolchain.

Design rules borrowed from OKF (reviewed as prior art), stated once and applied
everywhere:

1. **One truth.** The source files (their def headers and bodies) are the only
   stored truth. Every view below is *synthesized from headers at read time*;
   no projection is ever stored, so nothing can drift.
2. **Path-stable IDs.** A symbol is addressed by `module/def-name`, never by a
   line number, so IDs survive edits anywhere else in the file.
3. **Unknown keys preserved.** Views that get spliced back (phase 2) must
   tolerate extra clauses/annotations they do not understand, and must not
   reorder or drop them.

## 1. Manifest / index format

There is no stored manifest. `verit manifest <file.verit>` (alias: the first
section of `verit doc`) synthesizes the index from the def headers of the
entry module and everything reachable through `(import ...)`. A checked-in
copy may exist for convenience (`verit.manifest`), but it is a build product:
regenerating it must be byte-identical, and hand edits are forbidden.

Shape (plain text, line-oriented, machine-parseable):

```
$ verit manifest cli.verit
verit-manifest 1
module cli            cli.verit
  export cgenF           (x types fenv) -> string   requires: true     ensures: true
  export cgenMatch       (x env fenv) -> string     requires: true     ensures: true
  ...
module json           json.verit
  export jstr           (x) -> string              requires: true     ensures: true
  ...
```

- `module <id> <path>` - one per module. The **module ID** is the import path
  without the `.verit` extension, relative to the importing file's directory
  (`(import "json.verit")` → `json`). The entry file's module ID is its file
  stem (`cli.verit` → `cli`).
- One `export` line per def, fields separated by two-or-more spaces:
  `export <def-name> (<params>) -> <type>  requires: <rendered>  ensures: <rendered>`.
  Contracts render in surface syntax (`(>= ret 0)`), fully machine-readable.
- Symbol ID = `module/def-name`, e.g. `cli/cgenMatch`. In the manifest the
  module is implicit (the enclosing `module` line); in slice errors and
  cross-module references it is spelled out.
- Defs appear in file order (stable across regenerations as long as the file
  is not edited).
- Phase 3 (`provide`, see §4) additionally distinguishes `export` (public)
  from `private` lines; until then every def of every module is listed as an
  export because `import` merges everything.

## 2. `verit doc <file.verit>` - header-only view

Prints every def's signature and contracts, never a body expression. One def
per line, exactly the source form of its header, so a doc line is *valid
input* for the splicer of §5 (with a body appended).

```
$ verit doc examples/wordcount/wordcount.verit
; module wordcount - examples/wordcount/wordcount.verit
(def wc (lines words chars) (returns int) (requires true) (ensures (>= ret 0)))
(def main () (returns int) (requires true) (ensures true))
```

- A `;` comment line opens each module section: `; module <id> - <path>`.
- Each def line is the def's header rendered back to surface syntax:
  `(def <name> (<params>) (returns T) (requires C) (ensures C))`.
  `requires`/`ensures` default to `true` when absent in source, so the line
  shape is always the same.
- Multi-file programs: imports are followed (transitively, cycle-safe the same
  way `run` is); imported modules are listed first, each under its own module
  header, entry module last. Imported def lines are otherwise identical -
  their module is the section header, not a per-line prefix.
- `doc` works even when the program fails `check` (it only reads headers), but
  exits non-zero if a file in the import set cannot be read or has a bad
  `(import ...)` form - structured error, same codes as `run`.
- Nothing is stored; two runs with no file changes produce identical bytes.

## 3. `verit slice <file> <symbol>` - per-symbol view

The slice is the unit of agent attention: one def fully rendered, plus the
signatures of the defs it directly calls - enough context to edit it without
loading the file.

```
$ verit slice cli.verit cgenMatch
(def cgenMatch (x env fenv) (returns string) (requires true) (ensures true)
  <body rendered multi-line, indented, exactly as `verit show` renders it>)

; callees:
(def cgenMatchR (x i env fenv acc) (returns string) (requires true) (ensures true))
```

- The symbol argument is a path-stable name: `cgenMatch` (entry module) or
  `json/jstr` (cross-module). Within the entry module the bare name suffices.
- The def renders with the same pretty-printer `verit show` uses - surface
  syntax, not JSON.
- **Callees**: every direct application in the body whose target resolves to
  a def in the module set (built-ins like `print`/`jelem` are excluded), one
  signature line each, deduplicated, in first-use order. A comment
  `; callees:` separates the def from them. Transitive callees are NOT shown -
  the agent pulls them with further slices.
- Unknown symbol → structured error and exit 1:
  ```
  slice: unknown symbol 'cgenMath' in cli.verit
  hint: closest 'cgenMatch'; use verit doc for the full symbol list
  ```
  When no close match exists, the hint lists the first N available symbol IDs
  so an agent can recover without loading the file.

## 4. Module visibility semantics

Today (`#12`): `(import "path.verit")` pulls in *every* def of the imported
file - imports are merged before local defs, with `IMPORT_CYCLE`, `IO_ERROR`,
`BAD_IMPORT` errors. Nothing is private.

Phase 3 adds one form:

```
(provide jstr jnum jelem)
```

The form may be qualified with the module name (`(reader-provide jstr ...)`),
which is treated identically; the qualifier keeps the form's symbol unique per
module so bootstrap compilers predating `provide` can build a multi-module
program (they emit the form as an inert function).

- `(provide ...)` is a top-level form listing exported def names. If a module
  has **no** `provide` form, *all* its defs export (backward compatible -
  today's programs are unchanged).
- Importers see only provided defs. Referencing an un-provided def from
  another module fails at `check` time with
  `EXPORT_PRIVATE: <module>/<name> is not exported by <module>`.
- `requires`/`ensures` contracts are honored across the boundary at `check`
  (statically, where types are known) and at `run` (runtime checks, unchanged).
- `manifest`/`doc` list exported defs; `slice <module>/<name>` refuses private
  defs from outside the module with the same `EXPORT_PRIVATE` error. Within
  the module's own file, `doc`/`slice` see everything (they read the source).
- Round-trip guarantee: `doc`, `manifest`, and `slice` outputs are *pure
  projections*. They never rewrite, reformat, or annotate the source. Editing
  happens only by splice (§5).

## 5. Generation rules (the edit loop)

Agents never produce whole files and never produce raw JSON ASTs. The loop,
validated by the veritlang-test experiments ("surface text beats raw JSON AST
zero-shot"):

1. **Orient**: read `verit manifest <file>` (or `verit doc`) - symbol IDs and
   contracts, a few hundred lines at most.
2. **Focus**: `verit slice <file> <symbol>` - one def + callee signatures.
3. **Generate**: the agent writes a small text slice - the *full replacement*
   for one def, in the same surface shape the slicer prints (header line,
   indented body). Partial diffs, fuzzy matches, and line-number patches are
   rejected.
4. **Splice** (`verit splice <file> <symbol>`, phase 2): the tool parses the
   slice, matches it to the def by path-stable name (the node ID - never by
   line), replaces the whole def node in the canonical AST, and re-renders the
   file. Unknown clauses are preserved verbatim; known clauses keep their
   order. The result must `check` clean or the splice is rejected atomically
   (the file is left untouched).
5. **Verify**: run `verit check` / `verit test`; the suite is the gate.

Guarantees the toolchain owes the agent:

- Symbol IDs never shift when unrelated defs change.
- Every view is derivable from the file alone; no hidden state.
- Errors are structured (`CODE: message`) and recoverable - an unknown symbol
  never dead-ends the loop, it names what *is* available.

## Phase mapping

- **Phase 1 (#64):** `verit doc` (+ manifest section) exactly per §1–§2.
- **Phase 2 (#65):** `verit slice` per §3; splice per §5 lands with it or as a
  follow-up.
- **Phase 3 (#66):** `(provide ...)`, cross-module contract checks, and the
  dogfood split of `cli.verit` per §4; `doc`/`slice` consume the split through
  the same module-prefixed views.
- **Phase 4 (#73):** `verit surface <dir>` — the whole-directory view: provided
  symbols, import edges, cross-module call edges, and violations
  (`DUPLICATE_SYMBOL` / `EXPORT_PRIVATE` / `IMPORT_MISSING`), synthesized from
  the same `doc`/`slice`/`provide` primitives an agent uses.
