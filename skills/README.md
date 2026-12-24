# Agent skills for Verit

Skills in the [Agent Skills format](https://www.anthropic.com/news/agent-skills):
each skill is a directory with a `SKILL.md` whose YAML frontmatter declares
`name` and `description`, followed by the Markdown instructions. Progressive
disclosure: an agent loads `description` up front and reads the body only
when the skill applies.

- [`verit-edit-loop`](verit-edit-loop/SKILL.md) — navigate and edit Verit
  codebases through the agent-facing surface: `verit doc`/`verit surface`
  to orient, `verit slice` with path-stable symbol IDs to focus, whole-def
  replacement to edit, `verit check`/`run`/`prove` to verify.

The workflow the skill teaches is specified once in
[docs/agent-surface.md](../docs/agent-surface.md); what is trusted and what
is runtime-checked only is stated in
[docs/threat-model.md](../docs/threat-model.md).

To use with a supporting agent runtime, copy or symlink the skill directory
into that runtime's skills location (e.g. `~/.claude/skills/` or the
equivalent for your agent), or upload the skill to your agent platform.
