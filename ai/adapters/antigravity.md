# Antigravity adapter (App, CLI and IDE extensions)

- Global rules live in `~/.gemini/AGENTS.md` and project rules in
  `AGENTS.md`. Do not create a parallel `~/.gemini/config/AGENTS.md` or
  `GEMINI.md`.
- Make file edits with `edit_file` or `write_file` so hooks and checkpoints
  see them. In `run_command`, never edit files with `sed -i`, heredocs or
  redirections.
- Default to a single thread or Orchestrator with on-demand skills instead of
  custom subagents. Keep the user's selected model and thinking level; do not
  add persistent custom agents under `~/.gemini/config/agents/`.
- Inside T3 Code, `engineering-flow` step 7 and `council` follow
  `ai/skills/engineering-flow/references/cross-provider.md`. Outside T3 Code,
  use the built-in read-only `research` subagent (`Model: "inherit"`) for
  reviews when isolation helps, and `Model: "flash"` for broad searches or
  multi-page `research-primary-sources` lookups (`search_web` for single lookups).
- **Guardrails inside T3 Code:** T3 Code isolates Antigravity's profile and
  does **not** load `~/.gemini/config/hooks.json` or `antigravity-cli/settings.json`.
  The global Git `pre-push` hook still runs; run the repo's `ai.check` (if set
  in `git config --local`) and verification checks yourself before committing.
- Browser checks: in T3 Code use `preview_*` when browser work is requested;
  outside T3 use the built-in `browser` subagent (`Model: "flash"`) for
  interactive flows, and `playwright-cli` for reproducible scripted/CI checks.
- Native Antigravity slash commands (`/plan`, `/goal`, `/compact`) run at
  character 0; invoke `disable-model-invocation: true` skills via `:skill-name`
  or `/skill-name` at index 0.
- Engram's global MCP starts in `$HOME`: pass an explicit `project` matching
  the active repo name to `mem_context`, `mem_search` and `mem_save`.
- Keep tokens, `byok-secrets.json` and local App state (`config.json`,
  `projects/`) out of dotfiles.
