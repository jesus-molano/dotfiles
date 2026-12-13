# Antigravity adapter (App, CLI and IDE extensions)

- Global rules live in `~/.gemini/config/AGENTS.md` and project rules in
  `AGENTS.md`. Do not create a parallel `GEMINI.md` that duplicates or
  contradicts them.
- Make file edits with `edit_file` or `write_file` so hooks and checkpoints
  see them. In `run_command`, run generators and formatters, never edit files
  with `sed -i`, heredocs or redirections.
- Default to a single thread or Orchestrator (planner plus fast executor in
  one context) with on-demand skills instead of spawning custom subagents for
  narrow single tasks; avoid cold-start context duplication and extra quota
  burn.
- Keep the user's selected model, Orchestrator pairing and thinking level.
  Do not add persistent single-task custom agents under `~/.gemini/config/agents/`.
  When a broad read-only search or an unbiased clean-slate review is genuinely
  justified (medium or large diff per `engineering-flow` step 7), use the
  built-in read-only `research` subagent (`Model: "flash"` for searches,
  `Model: "pro"` or `inherit` for reviews) with the diff, test results and
  review criteria in its prompt. Keep the built-in `browser` subagent on
  `Model: "flash"`.
- Never run `/swarm`, `/boost`, `/teamwork`, `swarm` or `run_workflow` unless
  the user explicitly asks for them.
- The `ai-guard` hook and `permissions.deny` rules enforce the hard limits;
  every other limit above still applies.
- A stop or commit blocked by `project-gate` means the project's checks failed
  or the latest edits are not verified: fix the cause or run the verification,
  never skip or weaken a check.
- Suggest `/grill-me` and `/plan` before ambiguous changes, `/compact <focus>`
  after milestones, `/btw` for read-only side questions, `/rewind` or Revert
  (or `/fork` for experiments), and `/learn` to save durable lessons.
- Linear: read through the read-only `linear` server; writes follow
  `linear-workflow` and never stay permanently configured. Keep tokens,
  `~/.config/antigravity/byok-secrets.json` and local App state (`config.json`,
  `projects/`) out of dotfiles.
