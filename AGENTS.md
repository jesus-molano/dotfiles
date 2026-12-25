# Dotfiles working map

- `main` is the canonical source; `~/.dotfiles` must point to it after a change is merged and validated.
- Composition uses no profiles: it combines base, capabilities, bundles and local preferences (`dotfiles.toml` + `$XDG_CONFIG_HOME/dotfiles/host.toml`). Host state lives under XDG and is never versioned.
- **Chezmoi** manages `$HOME` from `home/` (`.chezmoiroot = home`). Never use `exact_` on shared directories with mutable app state; use `home/.chezmoiignore`, `home/.chezmoiremove`, and `run_onchange_after_16-bundle-cleanup.sh.tmpl`.
- Gaming bundles are portable and can be selected on any host. Keep hardware-specific adapters behind capabilities and explicit confirmation.
- Use `just check` for the hermetic Chezmoi simulation and validator check, `just ci` for the full reproducible suite, and `just plan` / `dotf diff` for read-only preflight before deploying.
- Treat `system-etc/` separately: target `/etc`, prior backup and explicit confirmation (`just check-system` / `just apply-system`).
- AI configuration lives in `ai/` and deploys via `scripts/sync-ai.py` (`just ai-plan`, `just ai-sync`, `just ai-check`, or automatically via Chezmoi `run_onchange_after_30-ai.*`). `sync-ai.py` is the sole owner of `~/.codex/AGENTS.md` and `~/.codex/agents/*.toml` on both Linux and Windows (see `docs/ai.md`).
- Deploy (`dotf up`, `chezmoi apply`, `just apply`, `just ai-sync`, `scripts/migrate-from-stow.sh --apply`) only from `~/.dotfiles` on `main`, after the PR is merged. Never deploy to live `$HOME` from a worktree or unmerged branch.
- Never read or show `.env`; run secrets only for the process that needs them through `with-secrets`.
- On CachyOS use Pacman or Shelly. CHWD owns the NVIDIA driver; never install generic branches or change ZRAM, boot, Btrfs, input or services without real inspection.
- Keep other people's changes and make small, reversible changes.
- Finish with the module's syntax checks, `just check`, `git diff --check` and a summary of tests and unverifiable risks.
