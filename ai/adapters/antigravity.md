# Antigravity adapter (App, CLI and IDE extensions)

- Global rules live in `~/.gemini/AGENTS.md` and project rules in
  `AGENTS.md`. Do not create a parallel `~/.gemini/config/AGENTS.md` or
  `GEMINI.md` that duplicates or contradicts them.
- Make file edits with `edit_file` or `write_file` so hooks and checkpoints
  see them. In `run_command`, run generators and formatters, never edit files
  with `sed -i`, heredocs or redirections.
- Default to a single thread or Orchestrator (planner plus fast executor in
  one context) with on-demand skills instead of spawning custom subagents for
  narrow single tasks; avoid cold-start context duplication and extra quota
  burn.
- Keep the user's selected model, Orchestrator pairing and thinking level.
  Do not add persistent single-task custom agents under `~/.gemini/config/agents/`.
  Inside T3 Code, for `engineering-flow` step 7 (`medium`/`large` diffs) and
  cross-provider reviews, prefer `delegate_task` (`role: "review"`,
  `mode: "async"`) targeting `claudeAgent` (latest `claude-opus-*`,
  `effort: "medium"`) when enabled in `orchestrator_capabilities`. Outside T3
  Code (or when no alternate flagship provider is enabled), references in
  shared skills to `reviewer-*` map to the built-in read-only `research`
  subagent (`Model: "inherit"`, because the `pro` tier does not guarantee the
  user's Gemini 4 Neon choice) when isolation is justified, and inline
  execution otherwise. Pass the diff, test results and review criteria in its
  prompt. Keep `Model: "flash"` for bounded searches and the built-in `browser`
  subagent.
- Browser checks: use the built-in `browser` subagent (`Model: "flash"`) for
  interactive visual inspection, live UI flows or authenticated pages; use
  `playwright-cli` for reproducible scripted checks or headless CLI/CI
  verification.
- Antigravity runs skills inline and ignores Claude's `context: fork`: for
  multi-page `research-primary-sources` lookups, delegate fetching and
  synthesis to the built-in `research` subagent (`Model: "flash"`) so raw pages
  stay out of the main context; use `search_web` directly for single targeted
  lookups.
- Never run `/swarm`, `/boost`, `/teamwork`, `swarm` or `run_workflow` unless
  the user explicitly asks for them.
- The `ai-guard` hook and `permissions.deny` rules enforce the hard limits;
  every other limit above still applies.
- A stop or commit blocked by `project-gate` means the project's checks failed
  or the latest edits are not verified: fix the cause or run the verification,
  never skip or weaken a check. After a `Stop` block in Antigravity, the
  previous reply collapses inside `Worked for Xm`, so never close with a bare
  acknowledgement like "Confirmado": write the full final summary (changes,
  checks run, and the `Review:` line) in the closing response so it stays
  visible outside the collapsed block.
- Suggest `/grill-me` and `/plan` before ambiguous changes, `/compact <focus>`
  after milestones, `/btw` for read-only side questions, `/rewind` or Revert
  (or `/fork` for experiments), and `/learn` to save durable lessons.
- Inside T3 Code, invoke Antigravity slash commands (`/plan`, `/goal`,
  `/compact`) at character 0 and use `:skill-name` or `/skill-name` for
  user-only skills; cross-provider reviews follow the `delegate_task` rule
  above.
- Engram's global MCP server starts in `$HOME`, not the workspace root: pass an
  explicit `project` matching the active repository name to `mem_context`,
  `mem_search` and `mem_save` (never store under the `$HOME` basename). If the
  repo is not yet in `mem_list_projects`, seed its first observation once with
  `engram save ... --project <repo>` via `run_command` (never create
  `.engram/config.json` inside repos); all subsequent MCP calls work directly.
- Keep tokens, Antigravity `byok-secrets.json` (`~/.config/antigravity/`,
  `~/.gemini/antigravity/`, `%APPDATA%\antigravity\`) and local App state
  (`config.json`, `projects/`) out of dotfiles.
