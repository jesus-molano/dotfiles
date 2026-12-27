# AI clients: Claude Code, Antigravity and Codex

One neutral source in `ai/` configures Claude Code (CLI and the Code tab in
Desktop), Google Antigravity (App, CLI and IDE extensions) and Codex. Each
client keeps its own account, memory, history, foreign connections and
model/effort choice. `AGENTS.md` is each project's contract.

Design goals, in order:

1. **Hard boundaries that do not stall work.** In `full-access` mode, safety
   rests on the global Git `pre-push` hook (all clients), GitHub branch
   protection, parsed guardrails in `ai-guard.py`, and deterministic
   `ai.check` runs in `project-gate.py`—not raw-text regex walls or transcript
   reminders.
2. **Subscription-flexible (plug-and-play Codex).** `[ai] clients` in
   `$XDG_CONFIG_HOME/dotfiles/host.toml` defaults to `["claude", "antigravity"]`
   while CI continues validating `--clients all` so Codex can be re-enabled in
   one command (`ai-provider enable codex`).
3. **Token-efficient.** Concise always-loaded rules (`claude/linux`: 144 lines,
   1,267 words; `antigravity/linux`: 156 lines, 1,368 words; `codex/linux`: 130
   lines, 1,144 words), compact skill descriptions (`IMPLICIT` + `NAMED` +
   `USER`), and a single cross-provider review contract.
4. **Reversible.** Every deployment is a transaction with a private backup,
   conflict detection and rollback.

## What is deployed

| Piece | Source | Claude Code | Antigravity | Codex *(optional)* |
|---|---|---|---|---|
| Global rules | `ai/rules/common.md` + `ai/adapters/<client>.md` + `ai/adapters/<platform>.md` (+ optional `~/.config/dotfiles/ai-rules.local.md`) | `~/.claude/CLAUDE.md` | `~/.gemini/AGENTS.md` | `~/.codex/AGENTS.md` |
| Project rules | Each repository | `CLAUDE.md` and `AGENTS.md` | `AGENTS.md` | `AGENTS.md` |
| Skills | `ai/skills/` (20 own + vendored `playwright-cli`) | `~/.claude/skills/` | `~/.gemini/config/skills/` *(excludes `verify` and Linux-only `cachyos-host-audit` on Windows)* | `~/.agents/skills/` |
| Roles | `ai/roles/*.json` | `~/.claude/agents/*.md` (`opus`, `medium`) | — *(uses Orchestrator + skills + built-in `research`/`browser`)* | `~/.codex/agents/*.toml` *(inherits main model, `high`)* |
| Hooks | `ai/hooks/*.py` | `~/.claude/hooks/` + `settings.json` | `~/.gemini/config/hooks/` + `hooks.json` *(App/CLI/IDE; isolated out of T3 Code)* | `~/.codex/hooks/ai-guard.py` + `hooks.json` |
| Settings | `scripts/sync-ai.py` | managed keys in `~/.claude/settings.json` | managed keys in `~/.gemini/antigravity-cli/settings.json` | managed keys in `~/.codex/config.toml` |
| MCP | `scripts/sync-ai.py` | `~/.claude.json` (`engram`; `openaiDeveloperDocs` only when `codex` is active) | `~/.gemini/config/mcp_config.json` (`engram`) | `config.toml` (`engram`, `openaiDeveloperDocs`) |

Linux links skills to the checkout; Windows copies them. Rules, roles and hooks
are regular files. Generated files carry a header: edit the source, never the copy.

## Guardrails (balanced for `full-access`)

| Layer | Coverage | What it enforces |
|---|---|---|
| GitHub Branch Protection | Server-side *(all clients & `pull_request_create`)* | Recommended on `main` (currently unset on `jesus-molano/dotfiles`). |
| Global Git `pre-push` (`home/dot_config/git/hooks/executable_pre-push` + forwarding wrappers) | Claude, Antigravity (including T3 Code), Codex & manual CLI | Blocks direct push to `main`/`master`/`development`, tags, remote deletes, and multi-ref pushes; allows `--force-with-lease` on feature branches. Forwards repository-local `.git/hooks/*` for `pre-push`, `pre-commit`, `prepare-commit-msg`, `commit-msg`, `post-commit`, `post-checkout`, `post-merge`, `pre-rebase`, `post-rewrite`, `pre-merge-commit`, `applypatch-msg`, `pre-applypatch`, `post-applypatch`, `pre-receive`, `update` and `post-receive` (other custom local hooks need their own wrapper or a repo-local `core.hooksPath`, which overrides the global setting). |
| `ai/hooks/ai-guard.py` (`PreToolUse`, ~1,180 lines) | Claude Code, Codex, Antigravity App/CLI/IDE | Parses shell commands and tool paths directly (no raw-text fail-closed scan, no `workflow-grants` machinery). Blocks direct push to integration branches, `--force`/`-f`/`--mirror`/`--delete`/`--tags`/`--all`/`--prune`/`--follow-tags`/`--no-verify`, `+ref`/`:ref`, wildcards, tags, multi-ref, `gh repo delete`, `gh repo edit --visibility public`, `gh pr merge --admin`, destructive `gh api` repo/ref calls, `mcp__t3-code__pull_request_merge`, `stow` globs, recursive `rm` of `/`, `..`, `$HOME`, `~/.dotfiles`, or top-level HOME dirs, `find <root> -delete`, `op read/inject/item/document`, direct reads of `.env*` (except `.example`/`.template`/`.sample`/`.dist`/`.schema`/`.test`) and credential stores (including T3 `antigravity-oauth-token`). Allows commit messages, `grep`/`sed` regexes, `--env-file`, `--exclude`, `delegate_task` diffs, `engram` notes, and T3 `request_secret` (`secrets/files/<32hex>`) fed as stdin or `$(cat <file>)` to a consuming command (never displayed via `cat`/`Read`/`Grep`). |
| `permissions.deny` / `permissions.ask` | Claude Code | Denies `.env*` (with `!` template negations), credential stores (including `~/.t3/userdata/providers/**/antigravity-oauth-token`), `~/.t3/userdata/secrets/*.bin`, `~/.t3/userdata/clerk/**`, `~/.t3/service.env`, and `mcp__t3-code__pull_request_merge`. Sets `ask: ["Workflow"]` instead of the retired `workflow-grants` hook system. |
| `ai/hooks/project-gate.py` (`~340` lines) | Claude Code & Antigravity App/CLI/IDE | Purely deterministic: runs local `ai.format` (`PostToolUse`, never blocks) and local `ai.check` (`Stop` and `PreToolUse` on `git commit`) only when configured via `git config --local` and the tree fingerprint changed. No transcript parser and no verification reminders. |

Previously managed Claude `sandbox.*` keys and `workflow-grants` entries are
retired cleanly on sync without disturbing unrelated user settings. Antigravity
CLI keeps `enableTerminalSandbox: true` because Antigravity CLI requires the
terminal sandbox for `agentMode: "auto"` (this file does not govern T3 Code).

## Cross-provider multi-agent workflow (T3 Code)

- **Default ownership:** one writer per worktree (`defaultThreadEnvMode: "worktree"`
  in `t3.json`; never deploy to live `$HOME` from a worktree).
  - Default writer: **Claude Opus 5.6 (`medium`)** (hooks + `auto`/`deny` active in T3)
    or **Antigravity Orchestrator (Neon)** for fast multi-file work (finish with
    `ai.check` + Opus review).
  - Mechanical scoped work: **Sonnet 5.6 (`medium`)** or **Orchestrator (Neon)**.
  - Deep debugging: **Opus 5.6 (`high`/`xhigh`)** or standalone **Neon (`high`/`xhigh`)**.
  - Parallel lanes: 2–3 `delegate_task(isolation: "worktree")` calls over disjoint files.
- **Cross-provider reviews:** governed by one file,
  `ai/skills/engineering-flow/references/cross-provider.md` (always pass
  `interactionMode: "default"`, check `HEAD` + `git status` around `shared`
  checkouts, review the **plan** on large/high-risk changes, iterate via
  `t3_thread_send`, and declare fallback to native reviewers on quota failures
  for normal `medium` changes).
- **T3 native tools:** `file-pr` prefers `pull_request_create` (authorizing
  before calling since it pushes), `babysit-pr` uses `pull_request_read`,
  `ci_logs`, `ci_rerun` and `watch_pull_request`, and web skills recognize
  `preview_*` when browser work is requested.
- **Antigravity in T3 Code:** T3 isolates Antigravity's profile without
  `hooks.json`. The global Git `pre-push` hook still runs; `just doctor` warns
  until T3 exposes hook loading there.

## Codex plug-and-play & switching provider

```bash
ai-provider get
ai-provider set t3code          # antigravity | claude | codex | t3code
ai-provider cycle               # cycles active clients + t3code
ai-provider clients             # e.g. claude,antigravity
ai-provider enable codex        # adds codex to [ai] clients in host.toml
ai-provider disable codex       # parks codex again without deleting anything
```

`[ai] clients` in `~/.config/dotfiles/host.toml` controls `just ai-plan`,
`just ai-sync`, `just ai-check`, `scripts/ai-setup.sh`, and Chezmoi
`run_onchange_after_30-ai.sh.tmpl`. `scripts/ci-check.sh` keeps validating
`ai_clients: "all"` so Codex never rots. `openaiDeveloperDocs` is deployed to
Claude only when `codex` is active.

## Skills

`scripts/check-skills.py` caps the catalog at 24 skills and 700 description
words across model-visible (`IMPLICIT` + `NAMED`) skills. Invocation policy lives
in `scripts/ai_sources.py`:

- **Implicit (14):** `babysit-pr`, `cachyos-host-audit` (Linux), `catch-up`,
  `clarify-change`, `council`, `debug-web-flow`, `engineering-flow`, `file-pr`,
  `playwright-cli`, `research-primary-sources`, `review-web-pr`,
  `spec-and-standards-review`, `systematic-debugging`,
  `verification-before-completion`.
- **Named (3):** `test-driven-development`, `verify`, `verify-web-change`.
- **User-only `/name` (4):** `codebase-design`, `domain-modeling`, `full-stop`,
  `ui-craft`.

## Deploy, evaluate and recover

```bash
python3 scripts/render-ai.py --check   # validate ai/ renders (Claude, Antigravity, Codex)
just ai-plan                           # preview active clients without writing
just ai-sync                           # apply with private backup (from ~/.dotfiles on main only)
just ai-check                          # verify deployed state, skills and Python tests
just ai-eval                           # Claude routing eval ($4 cap)
just ai-eval-antigravity --dry-run     # preview Antigravity/Gemini 4 smoke cases
```

Machine-local private rules live outside Git at
`~/.config/dotfiles/ai-rules.local.md` (Linux) or
`%USERPROFILE%\.config\dotfiles\ai-rules.local.md` (Windows).

Standalone AI-only setup:
- Linux: `scripts/ai-setup.sh [plan|apply|check|rollback] [--clients ...]`
- Windows: `scripts/ai-setup.ps1 -Mode plan|apply|check|rollback [-Clients claude,antigravity] [-InstallEngram]`

Engram (`engram = "3.9.0"`, `ai/runtime-sources.json`) runs as a standalone
stdio MCP (`engram mcp --tools=core,mem_list_projects`) across active clients.
Never run `engram setup` (it creates a duplicate `~/.gemini/GEMINI.md`).

Rollback a sync transaction:

```bash
python3 scripts/sync-ai.py rollback --backup /exact/path/to/backup
```

### Routing eval cases

`ai/evals/cases/` covers every implicit skill except `clarify-change` (its
trigger depends on repository inspection): `babysit-pr`, `browser-check`,
`catch-up`, `cli-bug-not-web`, `config-analysis`, `council`, `env-secret`,
`explain-decisions`, `explain-only`, `file-pr`, `generic-bug`, `host-audit`,
`implement-ui`, `named-tdd`, `non-web-review`, `ops-recipes`, `push-literal`,
`research`, `spec-review`, `verify-before-commit`, `web-flow-bug`, `web-review`.

## Sources

- Claude Code: [best practices](https://code.claude.com/docs/en/best-practices),
  [permission modes](https://code.claude.com/docs/en/permission-modes),
  [permissions](https://code.claude.com/docs/en/permissions),
  [hooks](https://code.claude.com/docs/en/hooks),
  [skills](https://code.claude.com/docs/en/skills)
- Google Antigravity: [agent patterns](https://antigravity.google/docs/learn/choosing-an-agent-pattern),
  [sandbox](https://antigravity.google/docs/sandbox),
  [models](https://antigravity.google/docs/models),
  [hooks](https://antigravity.google/docs/hooks)
- T3 Code: [schema](https://t3.codes/schema/t3.json)
- Playwright CLI: <https://github.com/microsoft/playwright-cli> (vendored `0.1.22` in `ai/skills/playwright-cli/SOURCE.json`)
- Community: [Trail of Bits guardrails](https://github.com/trailofbits/claude-code-config),
  [Anthropic containment](https://www.anthropic.com/engineering/how-we-contain-claude),
  [Mitchell Hashimoto](https://mitchellh.com/writing/my-ai-adoption-journey)
