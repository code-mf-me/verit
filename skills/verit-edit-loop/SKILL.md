---
name: verit-edit-loop
description: Edit and navigate Verit (.verit) codebases with the doc/slice/check agent surface — orient with verit doc or verit surface for the symbol index, pull one def at a time with verit slice using path-stable symbol IDs, replace whole defs instead of regex-editing files, then verify with verit check and verit run/prove. Use when reading, modifying, or reviewing .verit files or a Verit toolchain checkout.
---

# Verit edit loop

Verit codebases are designed for agent navigation: every view is synthesized
from def headers at read time, symbols are addressed by path-stable IDs, and
nothing is stored that can drift. The single source of truth for this
workflow is the repo's `docs/agent-surface.md` — read it if anything here
conflicts with it or needs more depth (manifest format, provide semantics,
generation guarantees).

## Workflow

1. **Orient — never read whole files first.**
   - One entry file: `verit doc <file.verit>` — signatures, contracts, and
     module sections; the entry file's defs are visible bare, imported defs
     are module-qualified.
   - A whole directory: `verit surface <dir>` — per-module symbol index,
     `; imports` / `; calls <module>/<symbol>` edges, and any
     `DUPLICATE_SYMBOL` / `EXPORT_PRIVATE` / `IMPORT_MISSING` violations
     (exit 1 means fix the violations first).
2. **Focus — one def at a time.**
   `verit slice <file.verit> <symbol>` prints one def fully rendered plus
   `; callees:` signature lines. Symbols are path-stable IDs: bare within
   the entry module (`doSlice`), `module/name` across imports
   (`render/docLine`). An unknown symbol is not a dead end — the error lists
     available IDs; use them.
3. **Edit — full def replacement.**
   Generate the *complete replacement text for one def* in the same surface
   shape the slicer prints (header line, indented body, contracts), and
   replace that def in the file. Never patch by line number, never emit raw
   JSON ASTs, never regex-edit a def in place: symbol IDs survive edits
   anywhere else in the file, and whole-def replacement is what keeps that
   true. (`verit splice` is the designed tool form of this step — see
   `docs/agent-surface.md` §5; until it ships, the equivalent is writing the
   full def replacement into the file.)
4. **Verify — the suite is the gate.**
   - `verit check <file.verit>` — types, contracts, `EXPORT_PRIVATE`
     violations across modules.
   - `verit run <file.verit>` (or `build` + run) — smoke behavior; runtime
     contract failures raise `REQUIRES_FAIL` / `ENSURES_FAIL`.
   - `verit prove <file.verit>` (needs `z3`) — symbolic contract checks;
     strings, effects, `%`, int `/`, and multi-param recursion are
     `SKIP`ped with a reason and stay runtime-checked. What is trusted and
     what is not is stated in the repo's `docs/threat-model.md`.
5. **Re-render views, never store them.** `doc`/`slice`/`surface` outputs
   are projections; regenerate instead of caching, and treat any checked-in
   manifest as a build product.

## Rules that keep the loop safe

- A `.verit` file is code: `exec` runs shell commands at build/run time.
  Never build or run untrusted sources (see `docs/threat-model.md`).
- Modules without `(provide ...)` export everything; a module with
  `(provide ...)` exports only those names — check before adding a
  cross-module caller.
- Edits to one def must not change the IDs of any other def; if a rename is
  needed, update callers in the same change.
