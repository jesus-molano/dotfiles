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

Linux links Claude and Antigravity skills to the checkout, while Codex writes
managed skill directories (carrying generated `agents/openai.yaml`); Windows
copies all skills. Rules, roles and hooks are regular files. Generated files
carry a header: edit the source, never the copy.

## Guardrails (balanced for `full-access`)

| Layer | Coverage | What it enforces |
|---|---|---|
| GitHub Ruleset | Server-side *(all clients & `pull_request_create`)* | Active on `main` (`id: 25757404`): enforces `deletion`, `non_fast_forward`, `pull_request` (currently `0` required approving reviews), and required status checks (`reproducible`, `Native Windows AI copies (standalone + Chezmoi)`). Because approving reviews are `0`, local merge blocks remain essential against accidental agent merges. |
| Global Git `pre-push` (`home/dot_config/git/hooks/executable_pre-push` + forwarding wrappers) | Linux *(Chezmoi)* & Windows *(`sync-ai.py`, preserving any custom `core.hooksPath`)* | Blocks direct push to `main`/`master`/`development`, tags, remote deletes, and multi-ref pushes; allows `--force-with-lease` on feature branches. Forwards repository-local `.git/hooks/*` for `pre-push`, `pre-commit`, `prepare-commit-msg`, `commit-msg`, `post-commit`, `post-checkout`, `post-merge`, `pre-rebase`, `post-rewrite`, `pre-merge-commit`, `applypatch-msg`, `pre-applypatch`, `post-applypatch`, `pre-receive`, `update` and `post-receive` (other custom local hooks need their own wrapper or a repo-local `core.hooksPath`, which overrides the global setting). |
| `ai/hooks/ai-guard.py` (`PreToolUse`) | Claude Code, Codex, Antigravity App/CLI/IDE | **Anti-accident guardrail, not an OS sandbox**: indirect reads (such as `python3 -c`, `node -e`, or shell variable expansion) are outside its threat model; real secret isolation relies on `with-secrets` and server-side GitHub Rulesets. Parses shell commands and tool paths directly (fail-closed when syntax cannot be parsed). Tracks `git switch`/`checkout` branch targets within chained commands (`git checkout -- <file>` does not suppress checking `main`), blocks direct push to integration branches, `--force`/`-f`/`--mirror`/`--delete`/`--tags`/`--all`/`--prune`/`--follow-tags`/`--no-verify`, `+ref`/`:ref`, wildcards, tags, multi-ref, `-c core.hooksPath`/`git config core.hooksPath` overrides, `gh repo delete`, `gh repo edit --visibility public`, all `gh pr merge` calls, PR merge/auto-merge and destructive `gh api` repo/ref calls (REST and GraphQL), `mcp__t3-code__pull_request_merge`, `stow` globs, recursive `rm` of `/`, `..`, `$HOME`, `~/.dotfiles`, `.git`, or top-level HOME dirs, `find <root> -delete`, `mkfs*`/`mke2fs`/`wipefs`, `dd of=/dev/...` (excluding pseudo-devices), `op read/inject/item/document`, direct reads of `.env*` (except `.example`/`.template`/`.sample`/`.dist`/`.schema`/`.test`) and credential stores (including T3 `antigravity-oauth-token`, `~/.grokbot` daemon credential/connection files, and `~/.config/Grok Bot/{sand-secrets.json,Cookies}`). Allows commit messages, `grep`/`sed` regexes, `--env-file`, `--exclude`, `delegate_task` diffs, `engram` notes, and T3 `request_secret` (`secrets/files/<32hex>`) fed as stdin or `$(cat <file>)` to a consuming command (never displayed via `cat`/`Read`/`Grep`). |
| `permissions.deny` / `permissions.ask` | Claude Code, Antigravity CLI & Codex | Claude denies `.env*` (with `!` template negations), credential stores (including `~/.t3/userdata/providers/**/antigravity-oauth-token`), `~/.t3/userdata/secrets/*.bin`, `~/.t3/userdata/clerk/**`, `~/.t3/service.env`, `~/.grokbot/local-exec-daemon-credential.json`, `~/.grokbot/local-exec-daemon-connection.json`, `~/.config/Grok Bot/sand-secrets.json`, `~/.config/Grok Bot/Cookies`, `~/.config/t3-updates/**`, and `mcp__t3-code__pull_request_merge`, and sets `ask` for `Workflow`, `Bash(git reset --hard)`, `Bash(git reset --hard *)`, and `Bash(git clean *)`. Antigravity CLI denies `$HOME` credential stores (including `.t3/userdata/providers`, `.grokbot/local-exec-daemon-{credential,connection}.json`, and `.config/Grok Bot/{sand-secrets.json,Cookies}`) plus exact workspace-relative `.env`, `.env.local`, `.env.production`, and `.env.development` (filename globs are unsupported in Antigravity path rules). Codex intentionally keeps `sandbox_mode = "danger-full-access"` (aligned with `home/dot_codex/config.template.toml` and `approval_policy = "never"`, so worktree `.git` writes and network remain functional when Codex is enabled). |
| `ai/hooks/project-gate.py` (`~340` lines) | Claude Code & Antigravity App/CLI/IDE | Purely deterministic: runs local `ai.format` (`PostToolUse`, never blocks) and local `ai.check` (`Stop` and `PreToolUse` on `git commit`) only when configured via `git config --local` and the tree fingerprint changed. No transcript parser and no verification reminders. |

Previously managed Claude `sandbox.*` keys, `permissions.disableBypassPermissionsMode`,
and `workflow-grants` entries are retired cleanly on sync without disturbing
unrelated user settings. Leaving `disableBypassPermissionsMode` unmanaged lets
T3 Code run Claude `full-access` with `bypassPermissions` (no downgrade to
approval checks) while `permissions.deny`, `ai-guard.py`, `project-gate.py`,
the global Git `pre-push` hook, and the GitHub Ruleset keep the hard limits;
`permissions.defaultMode: "auto"` and `autoMode.soft_deny` still cover sessions
outside `full-access`. Antigravity CLI keeps `enableTerminalSandbox: true`
because Antigravity CLI requires the terminal sandbox for `agentMode: "auto"`
(this file does not govern T3 Code).

## Cross-provider multi-agent workflow (T3 Code)

- **Default ownership:** one writer per worktree (`defaultThreadEnvMode: "worktree"`
  in `t3.json`; never deploy to live `$HOME` from a worktree).
  - Default writer: **Claude Opus 5.6 (`medium`)** (hooks + `deny` active in T3 `full-access`)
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

## Thread updates webhook (T3 Code)

`ai/hooks/t3-updates-webhook.py` (Linux) posts a JSON event to an external routine when
a T3 Code thread ends, fails or waits for the user. T3 Code 0.1.18 has no outbound
webhook that fits: its MCP Events webhooks serve only OAuth clients outside the host,
expire, and sign with HMAC instead of a bearer token. Two triggers share one sender:

| `reason` | Claude Code: hooks | Antigravity, Codex and others: `t3-updates-watch.service` |
|---|---|---|
| `completed` | `Stop` | run `completed` |
| `error` | `StopFailure`, or a run T3 marks `failed` | run `failed` |
| `pending_question` | `PreToolUse` on `AskUserQuestion`, `Notification` (MCP elicitation) | open `user_input` request |
| `pending_approval` | `PermissionRequest`, `Notification` (`permission_prompt`) | any other open request |

T3 loads no hooks for Antigravity, so the service runs the same script with `--watch`: every
5 s it reads new rows from T3's SQLite database, read-only. Both triggers ask the public
`t3 thread show --json` for the thread before they send anything.

- **Configuration:** `~/.config/t3-updates/url` and `~/.config/t3-updates/secret`
  (`chmod 600`), local only. Without both files nothing runs. They are read at delivery
  time and never reach arguments, output or the ledger.
- **Service:** `run_after_40-reload` enables it once on hosts with that configuration and
  restarts it on later applies; a manual `systemctl --user disable` is kept. `just doctor`
  warns when it is not active.
- **Data:** `threadId` comes from `T3CODE_THREAD_ID` or the database, `threadTitle` and `link`
  from the T3 CLI, `project` from the thread's Git repository, and `summary` from the last
  message, question, tool or request kind, or error type (200 characters at most). Unknown
  fields are left out.
- **Delivery:** 3 s timeout, no redirects; only the service retries, up to
  5 times and only when the connection never opened. Hooks use a detached worker and always
  exit 0. `~/.local/state/t3-updates/sent.json` keeps hashes of sent events (one per run,
  question or permission request) and the last HTTP status.
- **Not reported:** `SubagentStop` and the end of delegated child threads (their parent
  continues), interrupted runs, a run followed at once by another, and threads that wait
  for background work.
- **Limits:** the database is private to T3 and can change with an update. The service then
  logs the SQLite error (`journalctl --user -u t3-updates-watch`) and keeps trying; the
  Claude hooks are unaffected. Events while the service is stopped are not sent later.
- **Check it:** inside a T3 thread, `python3 ~/.claude/hooks/t3-updates-webhook.py --test "Hello"`
  sends one real event and prints only the HTTP status.

## Codex plug-and-play & switching provider

```bash
ai-provider get
ai-provider set t3code          # antigravity | claude | codex | t3code | grokbot
ai-provider cycle               # cycles active clients + t3code + grokbot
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
- **Named (3):** `test-driven-development`, `verify` *(kept because Claude Code v2.1.286+ automatically invokes a skill named `verify` before commits; `name-only` on Claude, excluded on Antigravity)*, `verify-web-change`.
- **User-only `/name` (4):** `codebase-design`, `domain-modeling`, `full-stop`, `ui-craft`.

Codex `agents/openai.yaml` metadata is generated dynamically at sync time from
`scripts/ai_sources.py` (`codex_openai_yaml()`) rather than checked in per skill.

## Maintenance & pruning policy

- **Failure-driven changes only (Hashimoto rule):** add new rules, scripts, or
  guard checks only in response to a concrete observed failure, noting the
  source/reason.
- **Expansion freeze (30–60 days):** avoid growing `ai/` or `scripts/` with
  speculative abstractions; after 60 days, review unused skills (starting with
  `codebase-design` and `domain-modeling`) for pruning.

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
- Community: [t3dotgg/tstack](https://github.com/t3dotgg/tstack) (MIT; provenance noted in `SOURCE.md` for `council`, `full-stop`, `file-pr`, `babysit-pr`, and `catch-up`),
  [Trail of Bits guardrails](https://github.com/trailofbits/claude-code-config),
  [Anthropic containment](https://www.anthropic.com/engineering/how-we-contain-claude),
  [Mitchell Hashimoto](https://mitchellh.com/writing/my-ai-adoption-journey)
