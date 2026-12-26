#!/usr/bin/env python3
"""Portable, transactional AI config sync. Preview never prints configuration values."""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import tomllib
from ai_sources import (
    ANTIGRAVITY_EXCLUDED_SKILLS, NAMED_SKILLS, USER_SKILLS, ROOT, LINUX_SKILLS,
    RETIRED, RETIRED_ROLES, RETIRED_SKILLS,
    hook_scripts, instructions, roles,
)

MISSING = {"$absent": True}
GRANTS = ".local/state/dotfiles/ai/workflow-grants"
LOCAL_RULES_REL = ".config/dotfiles/ai-rules.local.md"
ALL_CLIENTS = ("claude", "codex", "antigravity")
# Anchored regex (a plain `A|B` list is exact names, but `mcp__.*` needs the regex path).
# The prompt senders and MCP tools are checked only for the workflow opt-in keyword.
GUARD_MATCHER = ("^(Bash|PowerShell|Monitor|Workflow|Read|Grep|Write|Edit|MultiEdit"
                 "|CronCreate|ScheduleWakeup|RemoteTrigger|SendMessage|mcp__.*)$")
ANTIGRAVITY_GUARD_MATCHER = ("^(run_command|read_file|view_file|write_file|edit_file"
                             "|write_to_file|replace_file_content|multi_replace_file_content"
                             "|run_workflow|swarm|schedule|send_message|call_mcp_tool|mcp_.*)$")
MCP = {"openaiDeveloperDocs": "https://developers.openai.com/mcp"}
ANTIGRAVITY_MCP = {}
STDIO_MCP = {
    "engram": {
        "command": "engram",
        "args": ["mcp", "--tools=core,mem_list_projects"],
    }
}
ANTIGRAVITY_CLI_KEYS = {
    ("$schema",): "https://antigravity.google/schemas/v1/settings.json",
    ("agentMode",): "auto",
    ("enableTerminalSandbox",): True,
    ("artifactReviewPolicy",): "asks-for-review",
    ("usageIndicators",): ["context", "quota", "reset"],
    ("pickerGrouping",): "grouped",
    ("notifications",): True,
}
# Managed keys whose value is also the CLI schema default. The CLI (1.6.0) drops such keys when it
# saves settings.json, so an absent key already has this effective value: it is not a local change,
# and the sync does not write it back. A different value still conflicts.
ANTIGRAVITY_CLI_IMPLICIT = {
    ("agentMode",): "auto",
    ("artifactReviewPolicy",): "asks-for-review",
}
# Defaults set only on the first deployment and never owned afterwards. A later absence can be a
# /config choice of the CLI default, which the CLI then omits, so the sync must not set it again.
ANTIGRAVITY_CLI_DEFAULTS = {
    ("colorScheme",): "adaptive",
}
ANTIGRAVITY_DENY_READ_REL = (
    ".ssh", ".gnupg", ".aws", ".git-credentials", ".config/gh/hosts.yml",
    ".claude.json", ".claude/.credentials.json", ".codex/auth.json",
    ".config/antigravity/byok-secrets.json", ".gemini/antigravity/byok-secrets.json",
    ".t3/userdata/secrets", ".t3/userdata/clerk", ".t3/service.env",
)
ANTIGRAVITY_DENY_WRITE_REL = (GRANTS,)
def optional_notifier(program: str, otherwise: str = "") -> str:
    """Hook command for machines with only the AI layer, where Stow never installed the notifier:
    there it runs `otherwise`, or nothing."""
    fallback = f"else {otherwise}; " if otherwise else ""
    return f"if command -v {program} >/dev/null; then {program}; {fallback}fi"


NOTIFY = {"hooks": [{"type": "command", "command": optional_notifier("claude-notify"), "timeout": 5}]}
# The entry of earlier syncs: owned by ledgers with the old `notify` flag, and adopted without a ledger.
LEGACY_NOTIFY = {"hooks": [{"type": "command", "command": "claude-notify", "timeout": 5}]}
# Antigravity reads a decision from every Stop hook, as antigravity-notify prints.
ANTIGRAVITY_NOTIFY = optional_notifier("antigravity-notify", """echo '{"decision":"stop"}'""")
CLAUDE_KEYS = {
    ("language",): "spanish",
    ("permissions", "defaultMode"): "auto",
    # bypassPermissions skips the auto-mode classifier and its soft_deny rules.
    # Claude Desktop honors this key in user settings too (docs: desktop, admin settings).
    ("permissions", "disableBypassPermissionsMode"): "disable",
    ("attribution", "commit"): "",
    ("attribution", "pr"): "",
    ("attribution", "sessionUrl"): False,
    ("pluginConfigs", "agents-md@builtin", "options", "instructionFiles"): "claude-md-and-agents-md",
}
# User skills are hidden from the model; named skills show only their name.
CLAUDE_KEYS.update({("skillOverrides", name): "user-invocable-only" for name in sorted(USER_SKILLS)})
CLAUDE_KEYS.update({("skillOverrides", name): "name-only" for name in sorted(NAMED_SKILLS)})
# Defaults set only when the key is absent and never owned afterwards, so a later
# /model or local choice is kept. Main agent: Opus (the alias follows the latest
# Opus); reading roles set Sonnet in their own files.
CLAUDE_DEFAULTS = {("model",): "opus"}
# Deny rules apply before the auto-mode classifier. Read and Edit rules cover Claude's
# file tools and only the shell commands Claude Code recognizes (cat, head, sed, tee,
# redirections); indirect reads such as `grep -r`, interpreters or scripts pass them.
# The ai-guard hook blocks shell commands that name these same stores.
DENY = ["Read(**/.env)", "Read(**/.env.*)",
        # gitignore negation: carves templates out of the path rules listed before it,
        # so `cp .env.example .env` reads the template and Claude can edit it.
        "Read(!.env.example)", "Read(!.env.sample)", "Read(!.env.template)",
        "Edit(**/.env)", "Edit(**/.env.*)",
        "Edit(!.env.example)", "Edit(!.env.sample)", "Edit(!.env.template)",
        "Read(~/.ssh/**)", "Read(~/.gnupg/**)", "Read(~/.aws/**)", "Read(~/.git-credentials)",
        "Read(~/.config/gh/hosts.yml)", "Read(~/.claude.json)", "Read(~/.claude/.credentials.json)",
        "Read(~/.codex/auth.json)", "Read(~/.config/antigravity/byok-secrets.json)",
        "Read(~/.gemini/antigravity/byok-secrets.json)",
        "Read(~/AppData/Roaming/antigravity/byok-secrets.json)",
        "Read(~/.t3/userdata/secrets/*.bin)", "Read(~/.t3/userdata/clerk/**)",
        "Read(~/.t3/service.env)", "Edit(~/.t3/service.env)",
        # Workflow opt-in markers (ai-guard.py grant_path): %USERPROFILE%\.local\state on
        # Windows, the default XDG_STATE_HOME on Linux. Claude Code also adds Edit deny
        # paths to the sandbox denyWrite list.
        f"Edit(~/{GRANTS}/**)"]

# Claude Code sandbox, Linux only (native Windows is not supported). Deny rules stop only
# the reads Claude Code recognizes; the sandbox stops every sandboxed process at the OS level.
# Off by choice: its failures and retries slowed daily work. The other keys and lists only act
# when it is on, and stay deployed so that turning it on is a one-word change.
SANDBOX_KEYS = {
    ("sandbox", "enabled"): False,
    # Sandboxed commands still go to the auto-mode classifier and its soft_deny rules.
    ("sandbox", "autoAllowBashIfSandboxed"): False,
    # A blocked command may be retried unsandboxed, through the permission flow and ai-guard.
    ("sandbox", "allowUnsandboxedCommands"): True,
}
# Exact paths only: Claude Code expands a read glob to every path it matches, and a
# `~/**` glob walks all of HOME. Dotfiles in the working directory come from the
# Read(**/.env*) deny rules, which Claude Code merges into this list.
SANDBOX_DENY_READ = ["~/.env", "~/.env.op", "~/.ssh", "~/.gnupg", "~/.aws", "~/.git-credentials",
                     "~/.config/gh/hosts.yml", "~/.claude.json", "~/.claude/.credentials.json",
                     "~/.codex/auth.json", "~/.config/antigravity/byok-secrets.json",
                     "~/.gemini/antigravity/byok-secrets.json",
                     "~/.t3/userdata/secrets", "~/.t3/userdata/clerk", "~/.t3/service.env"]
# Narrower than the ~/.ssh deny, so it re-opens only the public signer list that
# `git log --show-signature` and `git verify-commit` read.
SANDBOX_ALLOW_READ = ["~/.ssh/allowed_signers"]
# The sync ledger, its backups and the workflow opt-in markers.
SANDBOX_DENY_WRITE = ["~/.local/state/dotfiles/ai", f"~/{GRANTS}"]
# Exact commands (or `cmd *` prefixes) that run outside the sandbox. They still go through
# the permission flow, the classifier and ai-guard. Dotfiles recipes read or write HOME by
# design; git over SSH, signed commits (1Password agent socket) and gh (hosts.yml) cannot
# work in the sandbox. See docs/ai.md, Sandbox.
SANDBOX_EXCLUDED = ["just ai-plan", "just ai-sync", "just ai-check", "just apply",
                    "just plan", "just status", "just doctor", "just doctor-live",
                    "git fetch *", "git pull *", "git push *", "git commit *", "gh *"]
# Keys whose local value the sync never adopts over, even with --adopt.
SECURITY_KEYS = {"sandbox", "permissions", "agentMode", "enableTerminalSandbox", "artifactReviewPolicy"}

# Rules for the auto-mode classifier (the default mode). "$defaults" keeps the built-ins.
AUTO_SOFT_DENY = [
    "$defaults",
    "Pushing to a remote unless the user authorized that exact repository, branch and commit in this conversation",
    "Reading, printing or copying secret files such as .env or credential stores, or revealing secret values",
    "Deleting, overwriting or formatting data outside the current task, or without confirming the exact target",
    "Running GNU Stow over every package, or changing /etc, boot, Btrfs, GPU drivers or system services without an explicit request",
    "Creating, editing or commenting on issues or pull requests in GitHub or issue trackers without explicit authorization",
    "Sending project source to an external service the task has not already been authorized to use",
    "Creating, changing or deleting workflow opt-in markers",
]


def parse_clients(spec: str) -> set[str]:
    if spec == "all":
        return set(ALL_CLIENTS)
    if spec == "both":
        return {"claude", "codex"}
    parts = [part.strip() for part in spec.split(",") if part.strip()]
    if not parts or any(part not in ALL_CLIENTS for part in parts):
        raise ValueError(f"Unknown client selection: {spec}")
    return set(parts)


def norm_antigravity_path(path: Path) -> str:
    # Antigravity normalizes Windows paths by stripping drive letters and using forward slashes.
    return re.sub(r"^[A-Za-z]:", "", path.as_posix())


def hook_command(home: Path, platform: str, script: str, folder: str = ".claude/hooks") -> str:
    # Windows has no reliable `python` on PATH (py launcher, Store alias), and a hook
    # that fails to start is ignored, so pin the interpreter that runs this sync.
    python = f'"{Path(sys.executable).as_posix()}"' if platform == "windows" else "python3"
    return f'{python} "{(home / folder / script).as_posix()}"'


def encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def snapshot(path: Path, *, skip_python_cache=False) -> dict:
    if is_reparse(path) and not path.is_symlink():
        raise ValueError(f"Unsupported reparse point: {path}")
    if path.is_symlink():
        return {"kind": "link", "target": os.readlink(path)}
    if not path.exists():
        return {"kind": "absent"}
    if path.is_file():
        return {"kind": "file", "data": encode(path.read_bytes()),
                "mode": stat.S_IMODE(path.stat().st_mode)}
    if path.is_dir():
        entries = {p.name: snapshot(p, skip_python_cache=skip_python_cache)
                   for p in sorted(path.iterdir())
                   if not (skip_python_cache and (p.name == "__pycache__" or p.suffix in {".pyc", ".pyo"}))}
        # Empty containers have no content to own or remove during rollback.
        entries = {name: child for name, child in entries.items()
                   if child != {"kind": "dir", "entries": {}}}
        return {"kind": "dir", "entries": entries}
    raise ValueError(f"Unsupported file type: {path}")


def file_value(text: str) -> dict:
    return {"kind": "file", "data": encode(text.encode("utf-8")), "mode": 0o600}


def equivalent(a: dict, b: dict) -> bool:
    # Windows permissions differ; the byte content and link identity are authoritative.
    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if k != "mode"}
        return v
    return clean(a) == clean(b)


def is_reparse(path: Path) -> bool:
    try:
        return bool(getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except FileNotFoundError:
        return False


def safe_path(path: Path, home: Path) -> None:
    if ".." in path.parts:
        raise ValueError(f"Path traversal not allowed: {path}")
    if not path.is_relative_to(home) or path == home:
        raise ValueError(f"Target outside HOME: {path}")
    for parent in path.parents:
        if parent == home:
            break
        if parent.is_symlink() or is_reparse(parent):
            raise ValueError(f"Linked directory not allowed: {parent}")
    if is_reparse(home) or home.is_symlink():
        raise ValueError("The selected HOME must be a real directory")
    if is_reparse(path) and not path.is_symlink():
        raise ValueError(f"Unsupported reparse point: {path}")


def atomic_file(path: Path, data: bytes, mode=0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ai-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def remove_empty_dirs(path: Path) -> None:
    """Remove an empty directory tree; fails closed if any file or symlink remains."""
    for child in sorted(path.iterdir()):
        if child.is_dir() and not child.is_symlink():
            remove_empty_dirs(child)
    path.rmdir()


def restore(path: Path, value: dict) -> None:
    kind = value["kind"]
    if kind == "file" and not (path.is_dir() and not path.is_symlink()):
        atomic_file(path, base64.b64decode(value["data"]), value.get("mode", 0o600))
        return
    if kind == "dir" and value.get("entries") == {}:
        if path.is_symlink() or path.is_file():
            raise ValueError(f"Folders are updated file by file, never replaced: {path}")
        path.mkdir(parents=True, exist_ok=True)
        return
    if kind == "dir" or (path.is_dir() and not path.is_symlink()):
        if kind != "absent":
            raise ValueError(f"Folders are updated file by file, never replaced: {path}")
    if kind == "link":
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(".ai-link-" + uuid.uuid4().hex)
        try:
            temporary.symlink_to(value["target"], target_is_directory=True)
            os.replace(temporary, path)
        finally:
            if temporary.is_symlink():
                temporary.unlink()
        return
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        remove_empty_dirs(path)
    if kind == "absent":
        return
    raise ValueError("Invalid backup type")


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return data


def get(data: dict, keys: tuple):
    node = data
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = node[key]
    return node


def put(data: dict, keys: tuple, value) -> None:
    node = data
    for key in keys[:-1]:
        node = node.setdefault(key, {})
        if not isinstance(node, dict):
            raise ValueError("A managed key needs a table/object parent")
    node[keys[-1]] = copy.deepcopy(value)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def known_blob(data: bytes, blobs: set[str]) -> bool:
    # A Windows checkout may have converted line endings on the way out.
    return git_blob(data) in blobs or git_blob(data.replace(b"\r\n", b"\n")) in blobs


def json_text(value: dict) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


class Sync:
    def __init__(self, home: Path, platform: str, clients="both", root=ROOT, adopt=False, interactive=False):
        self.home = Path(os.path.abspath(home))
        # Adopt copies left by an earlier deployment of this repository when the
        # ownership ledger is missing (lost state, another machine, a virtualized
        # AppData). Only provably generated or historical content is adopted.
        self.adopt = adopt
        self.interactive = interactive
        self.skipped = []
        self.adopted = []
        self._history = None
        self.root = root.resolve()
        self.platform = platform
        self.clients = parse_clients(clients)
        # Same place on every platform: %USERPROFILE%\.local\state is not virtualized
        # by MSIX, unlike AppData\Local (Claude Desktop and Codex are MSIX apps).
        self.state_dir = self.home / ".local/state/dotfiles/ai"
        self.legacy_state_dirs = ([self.home / "AppData/Local/dotfiles/ai",
                                   *sorted(self.home.glob("AppData/Local/Packages/*/LocalCache/Local/dotfiles/ai"))]
                                  if platform == "windows" else [])
        self.state_path = self.state_dir / "managed.json"
        safe_path(self.state_path, self.home)
        self.state_source = self.state_path
        if not self.state_path.exists():
            # Carry the ledger over from the old Windows location; the next apply
            # writes it to the new one and leaves the old file untouched.
            self.state_source = next((d / "managed.json" for d in self.legacy_state_dirs
                                      if (d / "managed.json").is_file()), self.state_path)
        self.state = read_json(self.state_source)
        self.next_state = copy.deepcopy(self.state)
        self.operations = []
        self.asset_expected = {}
        self.baselines = {}
        self.migration = read_json(self.root / "ai/migration.json")

    def _safe_text_diff(self, path: Path, current: dict, desired: dict) -> str:
        """Return a bounded unified diff only for regular non-secret text files."""
        import difflib
        if current.get("kind") != "file" or desired.get("kind") != "file":
            return f"({current.get('kind')} -> {desired.get('kind')})"
        try:
            old_text = base64.b64decode(current["data"]).decode("utf-8-sig").splitlines(keepends=True)
            new_text = base64.b64decode(desired["data"]).decode("utf-8-sig").splitlines(keepends=True)
        except (UnicodeDecodeError, KeyError, ValueError):
            return "(archivo binario o no UTF-8)"
        lines = list(difflib.unified_diff(old_text, new_text, fromfile=f"local:{path.name}", tofile=f"repo:{path.name}", n=2))
        if len(lines) > 80:
            lines = lines[:80] + [f"... ({len(lines) - 80} líneas más)\n"]
        return "".join(lines) or "(sin diferencias de texto)"

    def _resolve_asset_conflict(self, path: Path, current: dict, desired: dict, reason: str, is_recognized: bool) -> str:
        """Prompt user for asset conflict resolution. Returns 'adopt', 'replace', or 'skip'."""
        print(f"\n[CONFLICTO] {reason}: {path}", file=sys.stderr)
        if is_recognized:
            while True:
                choice = input("  Parece venir de este repo. ¿[a]doptar y actualizar / [k] conservar local / [q] cancelar? [a]: ").strip().lower()
                if choice in ("", "a", "adoptar"):
                    return "adopt"
                if choice in ("k", "saltar", "conservar"):
                    return "skip"
                if choice in ("q", "cancelar"):
                    raise ValueError(f"{reason}: {path}")
        while True:
            extra = " / [d] ver diff" if current.get("kind") == "file" and desired.get("kind") == "file" else ""
            choice = input(f"  ¿[r] usar versión del repo (con backup) / [k] conservar local{extra} / [q] cancelar? [k]: ").strip().lower()
            if choice == "d" and extra:
                print(self._safe_text_diff(path, current, desired), file=sys.stderr)
                continue
            if choice in ("r", "reemplazar", "repo"):
                return "replace"
            if choice in ("", "k", "saltar", "conservar"):
                return "skip"
            if choice in ("q", "cancelar"):
                raise ValueError(f"{reason}: {path}")

    def _resolve_key_conflict(self, path: Path, route: tuple, reason: str) -> str:
        """Prompt user for a single JSON/TOML key conflict without printing secret values."""
        print(f"\n[CONFLICTO] {reason}: {path} ({'.'.join(map(str, route))})", file=sys.stderr)
        while True:
            choice = input("  ¿[r] usar valor del repo (con backup) / [k] conservar local / [q] cancelar? [k]: ").strip().lower()
            if choice in ("r", "reemplazar", "repo"):
                return "replace"
            if choice in ("", "k", "saltar", "conservar"):
                return "skip"
            if choice in ("q", "cancelar"):
                raise ValueError(f"{reason}: {path} ({'.'.join(map(str, route))})")

    def observe(self, path):
        safe_path(path, self.home)
        current = snapshot(path)
        if str(path) in self.baselines and not equivalent(current, self.baselines[str(path)]):
            raise ValueError(f"Concurrent change while reading: {path}")
        self.baselines[str(path)] = current
        return current

    def read_config(self, path: Path, kind="json"):
        value = self.observe(path)
        if value["kind"] not in {"file", "absent"}:
            raise ValueError(f"Linked configuration not supported: {path}")
        raw = base64.b64decode(value["data"]).decode("utf-8-sig") if value["kind"] == "file" else ""
        document = (tomllib.loads(raw) if kind == "toml" else json.loads(raw)) if raw.strip() else {}
        if not isinstance(document, dict):
            raise ValueError(f"Expected a configuration object: {path}")
        return raw, document

    def asset(self, path: Path, desired: dict, legacy=False):
        current = self.observe(path)
        key = str(path.relative_to(self.home))
        previous = self.state.get(key)
        if previous and not equivalent(current, previous["value"]) and not equivalent(current, desired):
            if self.interactive:
                action = self._resolve_asset_conflict(path, current, desired, "Conflict: managed file modified", False)
                if action == "skip":
                    self.skipped.append(str(path))
                    self.next_state[key] = previous
                    return
            else:
                raise ValueError(f"Conflict: managed file modified: {path}")
        empty_container = current == {"kind": "dir", "entries": {}} and desired["kind"] == "dir"
        if not previous and current["kind"] != "absent" and not empty_container and not equivalent(current, desired) and not legacy:
            is_recognized = self.recognized(path, current)
            if self.adopt and is_recognized:
                self.adopted.append(str(path))
            elif self.interactive:
                action = self._resolve_asset_conflict(path, current, desired, "Conflict: foreign target", is_recognized)
                if action == "adopt":
                    self.adopted.append(str(path))
                elif action == "skip":
                    self.skipped.append(str(path))
                    return
            else:
                raise ValueError(f"Conflict: foreign target: {path}")
        self.next_state[key] = {"value": desired}
        self.asset_expected[str(path)] = desired
        if not equivalent(current, desired):
            self.asset_operations(path, current, desired)

    def asset_operations(self, path: Path, current: dict, desired: dict):
        if current["kind"] == "dir" or desired["kind"] == "dir":
            if current["kind"] not in {"dir", "absent"} or desired["kind"] not in {"dir", "absent"}:
                raise ValueError(f"Folder type change needs review: {path}")
            before_entries = current.get("entries", {})
            after_entries = desired.get("entries", {})
            for name in sorted(set(before_entries) | set(after_entries)):
                before = before_entries.get(name, {"kind": "absent"})
                after = after_entries.get(name, {"kind": "absent"})
                if not equivalent(before, after):
                    self.asset_operations(path / name, before, after)
            if current["kind"] == "dir" and desired["kind"] == "absent":
                self.operations.append({"path": str(path), "before": {"kind": "dir", "entries": {}}, "after": {"kind": "absent"}})
        else:
            self.operations.append({"path": str(path), "before": current, "after": desired})

    def merged(self, path: Path, original: dict, desired: dict, keys: dict, text: str,
               implicit: dict | None = None):
        """Record managed keys and fail on a local change to one of them.

        `implicit` maps keys that the client may omit to the value an absent key has.
        """
        implicit = implicit or {}
        current = self.observe(path)
        if current["kind"] not in {"file", "absent"}:
            raise ValueError(f"Linked configuration not supported: {path}")
        key = str(path.relative_to(self.home))
        previous = self.state.get(key, {}).get("keys", [])

        def effective(data: dict, route: tuple):
            value = get(data, route)
            return implicit[route] if value == MISSING and route in implicit else value

        kept_local_routes: dict[tuple, object] = {}
        for item in previous:
            route = tuple(item["path"])
            # Unrelated JSON/TOML fields may change freely; managed fields may not.
            if effective(original, route) != item["value"] and get(original, route) != get(desired, route):
                if self.interactive:
                    action = self._resolve_key_conflict(path, route, "Conflict: managed key modified")
                    if action == "skip":
                        self.skipped.append(f"{path} ({'.'.join(map(str, route))})")
                        kept_local_routes[route] = item["value"]
                        if route in keys:
                            local_val = get(original, route)
                            if local_val != MISSING:
                                put(desired, route, local_val)
                            else:
                                node = desired
                                for part in route[:-1]:
                                    if not isinstance(node, dict) or part not in node:
                                        node = None
                                        break
                                    node = node[part]
                                if isinstance(node, dict):
                                    node.pop(route[-1], None)
                        continue
                else:
                    raise ValueError(f"Conflict: managed key modified: {path} ({'.'.join(route)})")
        owned = {tuple(item["path"]) for item in previous}
        for route in keys:
            # Adopting a key the user already set to something else would erase their choice;
            # for sandbox and permission keys it could also weaken a local hardening.
            adopt = self.adopt and not previous and route[0] not in SECURITY_KEYS
            if (route not in owned and not adopt and get(desired, route) != MISSING
                    and get(original, route) not in (MISSING, get(desired, route))):
                if self.interactive:
                    action = self._resolve_key_conflict(path, route, "Conflict: new key already has a different local value")
                    if action == "skip":
                        self.skipped.append(f"{path} ({'.'.join(map(str, route))})")
                        put(desired, route, get(original, route))
                        kept_local_routes[route] = MISSING
                        continue
                else:
                    raise ValueError(f"Conflict: new key already has a different local value: {path} ({'.'.join(map(str, route))})")
        if original != desired and kept_local_routes and path.suffix == ".toml":
            print(f"[AVISO] Se conserva {path} íntegro por clave omitida interactivamente.", file=sys.stderr)
            return
        projection = [
            {"path": list(route), "value": effective(desired, route)}
            for route in keys
            if route not in kept_local_routes
        ]
        for route, old_value in kept_local_routes.items():
            if old_value != MISSING:
                projection.append({"path": list(route), "value": old_value})
        self.next_state[key] = {"keys": projection}
        if original != desired:
            after = file_value(text)
            if current["kind"] == "file":
                after["mode"] = current["mode"]
            if kept_local_routes and path.suffix == ".json":
                after = file_value(json_text(desired))
                if current["kind"] == "file":
                    after["mode"] = current["mode"]
            self.operations.append({"path": str(path), "before": current, "after": after})

    def managed_entries(self, path: Path, original: dict, desired: dict, wanted: list) -> list:
        """Own single list items (deny rules, hook groups), never the whole list.

        Foreign entries stay untouched. A managed entry that the user removed is a
        conflict; one that the source no longer wants is removed.
        """
        previous = self.state.get(str(path.relative_to(self.home)), {})
        owned = [(tuple(route), entry) for route, entry in previous.get("entries", [])]
        if previous.get("notify") or self.adopt and not previous:
            owned.append((("hooks", "Stop"), LEGACY_NOTIFY))
        skipped_entries = []
        for route, entry in owned:
            current = get(original, route)
            present = isinstance(current, list) and entry in current
            if (route, entry) in wanted and not present:
                if self.interactive:
                    action = self._resolve_key_conflict(path, route, "Conflict: managed entry removed")
                    if action == "skip":
                        self.skipped.append(f"{path} ({'.'.join(map(str, route))})")
                        skipped_entries.append((route, entry))
                        continue
                else:
                    raise ValueError(f"Conflict: managed entry removed: {path} ({'.'.join(route)})")
            if (route, entry) not in wanted and present:
                get(desired, route).remove(entry)
        for route, entry in wanted:
            if (route, entry) in skipped_entries:
                continue
            items = get(desired, route)
            if items == MISSING:
                put(desired, route, [])
                items = get(desired, route)
            if not isinstance(items, list):
                raise ValueError(f"Expected a list: {path} ({'.'.join(route)})")
            if entry not in items:
                items.append(copy.deepcopy(entry))
        return [[list(route), entry] for route, entry in wanted if (route, entry) not in skipped_entries]

    def history_blobs(self) -> set[str]:
        """Git blob ids of every version of ai/ and the old Codex skill folder."""
        if self._history is None:
            try:
                out = subprocess.run(["git", "-C", str(self.root), "log", "--all", "--no-renames", "--format=",
                                      "--raw", "--no-abbrev", "--", "ai", "codex/.agents/skills"],
                                     capture_output=True, text=True, check=True).stdout
                self._history = {line.split()[3] for line in out.splitlines() if line.startswith(":")}
            except (OSError, subprocess.CalledProcessError):
                self._history = set()
        return self._history

    def recognized(self, path: Path, value: dict) -> bool:
        """True when a foreign-looking destination is an earlier copy of this repository's output."""
        if value["kind"] == "link":
            return Path(os.path.abspath(os.path.join(path.parent, value["target"]))).is_relative_to(self.root)
        if value["kind"] == "dir":
            files = []
            def walk(node):
                for child in node.get("entries", {}).values():
                    if child["kind"] == "dir":
                        walk(child)
                    elif child["kind"] == "file":
                        files.append(base64.b64decode(child["data"]))
                    else:
                        files.append(None)
            walk(value)
            blobs = self.history_blobs()
            return bool(files) and all(data is not None and known_blob(data, blobs) for data in files)
        if value["kind"] != "file":
            return False
        data = base64.b64decode(value["data"])
        if data.startswith((b"<!-- Generated by scripts/render-ai.py from ai/", b"# Generated from ai/roles.")):
            return True
        if path.parent.name == "agents" and data.startswith(f"---\nname: {path.stem}\n".encode()):
            return (self.root / "ai/roles" / f"{path.stem}.json").is_file()
        return known_blob(data, self.history_blobs())

    def known_legacy_file(self, path, source):
        if path.is_symlink():
            return path.resolve() == source.resolve()
        if path.is_file():
            return hashlib.sha256(path.read_bytes()).hexdigest() == self.migration.get(str(source.relative_to(self.root)))
        return False

    def skills(self, client):
        folders = {"codex": ".agents/skills", "claude": ".claude/skills", "antigravity": ".gemini/config/skills"}
        folder = self.home / folders[client]
        for source in sorted((self.root / "ai/skills").iterdir()):
            if not source.is_dir() or (self.platform == "windows" and source.name in LINUX_SKILLS):
                continue
            if client == "antigravity" and source.name in ANTIGRAVITY_EXCLUDED_SKILLS:
                continue
            # Generated bytecode is not a skill asset. Backups and observed
            # destinations still use complete snapshots for safe rollback.
            value = snapshot(source, skip_python_cache=True)
            if any(p.is_symlink() for p in source.rglob("*")):
                raise ValueError(f"Skill source contains links: {source}")
            target = folder / source.name
            desired = value if self.platform == "windows" else {"kind": "link", "target": str(source)}
            legacy = target.is_symlink() and target.resolve() == self.root / "codex/.agents/skills" / source.name
            self.asset(target, desired, legacy)
        for name in RETIRED:
            target = folder / name
            if target.is_symlink() and target.resolve() in {
                self.root / "codex/.agents/skills" / name,
                self.home / "dev/project-atlas/skills" / name,
            }:
                self.asset(target, {"kind": "absent"}, legacy=True)
            elif target.exists() or target.is_symlink():
                raise ValueError(f"Review the foreign Atlas skill before retiring it: {target}")
        for name in sorted(RETIRED_SKILLS):
            target = folder / name
            rel = str(target.relative_to(self.home))
            linked_here = target.is_symlink() and target.resolve() == (self.root / "ai/skills" / name).resolve()
            if rel in self.state or linked_here:
                self.asset(target, {"kind": "absent"}, legacy=linked_here)
        if client == "antigravity":
            for name in sorted(ANTIGRAVITY_EXCLUDED_SKILLS):
                target = folder / name
                rel = str(target.relative_to(self.home))
                linked_here = target.is_symlink() and target.resolve() == (self.root / "ai/skills" / name).resolve()
                if rel in self.state or linked_here:
                    self.asset(target, {"kind": "absent"}, legacy=linked_here)

    def local_rules(self) -> str | None:
        # Read relative to self.home (never XDG_CONFIG_HOME or AppData\Local) so tests
        # stay hermetic and Windows MSIX apps do not redirect the private overlay.
        path = self.home / LOCAL_RULES_REL
        value = self.observe(path)
        if value["kind"] == "link":
            raise ValueError(f"Linked local AI rules not allowed: {path}")
        if value["kind"] == "absent":
            return None
        if value["kind"] != "file":
            raise ValueError(f"Expected a regular file for local AI rules: {path}")
        return base64.b64decode(value["data"]).decode("utf-8-sig").replace("\r\n", "\n").strip() or None

    def claude(self):
        base = self.home / ".claude"
        local_rules = self.local_rules()
        self.asset(base / "CLAUDE.md", file_value(instructions("claude", self.platform, self.root, local_rules)))
        for name, text in roles("claude", self.platform, self.root).items():
            self.asset(base / "agents" / name, file_value(text))
        for name in sorted(RETIRED_ROLES):
            target = base / "agents" / f"{name}.md"
            if str(target.relative_to(self.home)) in self.state:
                self.asset(target, {"kind": "absent"})
        for name, text in hook_scripts(self.root).items():
            self.asset(base / "hooks" / name, file_value(text))
        path = base / "settings.json"
        _, original = self.read_config(path)
        desired = copy.deepcopy(original)
        keys = dict(CLAUDE_KEYS)
        if self.platform == "linux":
            keys.update(SANDBOX_KEYS)
        keys[("statusLine",)] = {"type": "command", "padding": 0,
                                 "command": hook_command(self.home, self.platform, "statusline.py")}
        for route, value in keys.items():
            put(desired, route, value)
        for route, value in CLAUDE_DEFAULTS.items():
            if get(original, route) == MISSING:
                put(desired, route, value)
        settings_keys = self.state.get(str(path.relative_to(self.home)), {}).get("keys", [])
        for name in sorted(RETIRED_SKILLS):
            if any(item.get("path") == ["skillOverrides", name] for item in settings_keys):
                desired.get("skillOverrides", {}).pop(name, None)
                keys[("skillOverrides", name)] = MISSING
        guard_hook = {"type": "command", "command": hook_command(self.home, self.platform, "ai-guard.py"), "timeout": 10}
        guard = {"matcher": GUARD_MATCHER, "hooks": [guard_hook]}
        wanted = [(("permissions", "deny"), rule) for rule in DENY] + [(("hooks", "PreToolUse"), guard)]
        # The same guard records the user's workflow opt-in from a typed prompt or /workflow-authoring.
        wanted.append((("hooks", "UserPromptSubmit"), {"hooks": [guard_hook]}))
        wanted.append((("hooks", "UserPromptExpansion"), {"matcher": "workflow-authoring", "hooks": [guard_hook]}))
        wanted += [(("autoMode", "soft_deny"), rule) for rule in AUTO_SOFT_DENY]
        # Per-project gate: runs project commands only where a repository sets ai.format /
        # ai.check in its Git config; the Stop and pre-commit entries remind Claude to verify edits.
        gate = hook_command(self.home, self.platform, "project-gate.py")
        wanted.append((("hooks", "PostToolUse"), {"matcher": "Write|Edit|MultiEdit", "hooks": [
            {"type": "command", "command": f"{gate} format", "timeout": 30}]}))
        wanted.append((("hooks", "PreToolUse"), {"matcher": "^(Bash|PowerShell)$", "hooks": [
            {"type": "command", "command": f"{gate} commit", "timeout": 30}]}))
        wanted.append((("hooks", "Stop"), {"hooks": [
            {"type": "command", "command": f"{gate} check", "timeout": 300}]}))
        if self.platform == "linux":
            wanted.append((("hooks", "Stop"), NOTIFY))
            wanted += [(("sandbox", "filesystem", "denyRead"), path) for path in SANDBOX_DENY_READ]
            wanted += [(("sandbox", "filesystem", "allowRead"), path) for path in SANDBOX_ALLOW_READ]
            wanted += [(("sandbox", "filesystem", "denyWrite"), path) for path in SANDBOX_DENY_WRITE]
            wanted += [(("sandbox", "excludedCommands"), command) for command in SANDBOX_EXCLUDED]
        entries = self.managed_entries(path, original, desired, wanted)
        self.merged(path, original, desired, keys, json_text(desired))
        self.next_state[str(path.relative_to(self.home))]["entries"] = entries
        path = self.home / ".claude.json"
        _, original = self.read_config(path)
        desired = copy.deepcopy(original)
        keys = {}
        for name, url in MCP.items():
            route = ("mcpServers", name)
            old = get(original, route)
            if old != MISSING and (not isinstance(old, dict) or old.get("url") != url or old.get("type") != "http"):
                raise ValueError(f"Different local connection: {name}; kept, not replaced")
            for field, value in {"type": "http", "url": url}.items():
                keys[route + (field,)] = value
                put(desired, route + (field,), value)
        for name, spec in STDIO_MCP.items():
            route = ("mcpServers", name)
            old = get(original, route)
            expected = {"type": "stdio", "command": spec["command"], "args": spec["args"]}
            if old != MISSING and (
                not isinstance(old, dict)
                or old.get("type", "stdio") != "stdio"
                or old.get("command") != expected["command"]
                or old.get("args") != expected["args"]
            ):
                raise ValueError(f"Different local connection: {name}; kept, not replaced")
            for field, value in expected.items():
                keys[route + (field,)] = value
                put(desired, route + (field,), value)
        # Retire only the named integrations, leaving all other connections untouched.
        desired.get("mcpServers", {}).pop("component-atlas", None)
        keys[("mcpServers", "component-atlas")] = MISSING
        old_linear = get(original, ("mcpServers", "linear"))
        linear_owned = any(
            item.get("path", [])[:2] == ["mcpServers", "linear"]
            for item in self.state.get(".claude.json", {}).get("keys", [])
        )
        if old_linear == {"type": "http", "url": "https://mcp.linear.app/mcp/readonly"}:
            desired.get("mcpServers", {}).pop("linear", None)
            keys[("mcpServers", "linear")] = MISSING
        elif linear_owned:
            if old_linear != MISSING:
                raise ValueError(f"Conflict: managed key modified: {path} (mcpServers.linear)")
            keys[("mcpServers", "linear")] = MISSING
        self.merged(path, original, desired, keys, json_text(desired))
        self.skills("claude")

    def codex(self):
        # Single owner across Linux and Windows: AGENTS.md and agents/*.toml are
        # always written as regular files with local_rules merged in directly.
        base = self.home / ".codex"
        local_rules = self.local_rules()
        legacy_agents_md = self.root / "codex/.codex/AGENTS.md"
        agents_target = base / "AGENTS.md"
        agents_legacy = self.known_legacy_file(agents_target, legacy_agents_md) or (
            agents_target.is_symlink() and agents_target.resolve() == legacy_agents_md.resolve()
        )
        desired = file_value(instructions("codex", self.platform, self.root, local_rules))
        self.asset(agents_target, desired, agents_legacy)
        override = base / "AGENTS.override.md"
        override_rel = str(override.relative_to(self.home))
        if override_rel in self.state and self.state[override_rel].get("value", {}).get("kind", "absent") != "absent":
            self.asset(override, {"kind": "absent"})
        role_files = roles("codex", self.platform, self.root)
        for name, text in role_files.items():
            legacy_role = self.root / "codex/.codex/agents" / name
            target_role = base / "agents" / name
            role_legacy = self.known_legacy_file(target_role, legacy_role) or (
                target_role.is_symlink() and target_role.resolve() == legacy_role.resolve()
            )
            self.asset(target_role, file_value(text), role_legacy)
        for name in sorted(RETIRED_ROLES):
            target = base / "agents" / f"{name}.toml"
            rel = str(target.relative_to(self.home))
            source = self.root / "codex/.codex/agents" / f"{name}.toml"
            legacy = target.is_symlink() and target.resolve() == source.resolve()
            if rel in self.state or legacy:
                self.asset(target, {"kind": "absent"}, legacy)
        # Same guard as Claude: Codex hooks.json uses the same schema and stdin
        # contract. Codex runs a new user hook only after it is trusted in /hooks.
        guard_script = hook_scripts(self.root)["ai-guard.py"]
        self.asset(base / "hooks/ai-guard.py", file_value(guard_script))
        path = base / "hooks.json"
        _, original = self.read_config(path)
        desired = copy.deepcopy(original)
        guard = {"matcher": "Bash|apply_patch", "hooks": [{"type": "command", "timeout": 10,
                 "command": hook_command(self.home, self.platform, "ai-guard.py", ".codex/hooks")}]}
        entries = self.managed_entries(path, original, desired, [(("hooks", "PreToolUse"), guard)])
        self.merged(path, original, desired, {}, json_text(desired))
        self.next_state[str(path.relative_to(self.home))]["entries"] = entries
        mod = runpy.run_path(str(self.root / "scripts/sync-codex-config.py"))
        path = base / "config.toml"
        raw, original = self.read_config(path, "toml")
        # Reuse the existing line-preserving merger, with platform-specific notification.
        if self.platform == "windows":
            mod["DESIRED_TOP"].pop("notify", None)
            # render's desired_state is Linux-specific; use the same set_key contract.
        lines = raw.splitlines(keepends=True)
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        keys = {}
        mod["drop_retired_models"](lines)
        for key, value in mod["DEFAULT_TOP"].items():
            if key not in original:
                mod["set_key"](lines, None, key, value)
        for key, value in mod["DESIRED_TOP"].items():
            # A foreign notifier is a local integration, not ours to replace.
            if key == "notify" and key in original and original[key] != ["codex-notify"]:
                continue
            mod["set_key"](lines, None, key, value)
            keys[(key,)] = True
        for section, fields in mod["DESIRED_SECTIONS"].items():
            for key, value in fields.items():
                mod["set_key"](lines, section, key, value)
                keys[(section, key)] = True
        # Only a normal named TOML table is removed. Complex forms fail closed below.
        raw = "".join(lines)
        raw = re.sub(r'^\[mcp_servers\.(?:component-atlas|"component-atlas")(?:\.[^\]]+)?\][^\n]*\n.*?(?=^\[|\Z)', '', raw, flags=re.M | re.S)
        current = tomllib.loads(raw)
        if not isinstance(current.get("mcp_servers", {}), dict):
            raise ValueError("mcp_servers must be a table; configuration kept")
        if "component-atlas" in current.get("mcp_servers", {}):
            raise ValueError("Complex Atlas MCP format: needs an explicit migration")
        retired_codex_mcps = []
        codex_state_keys = self.state.get(str(path.relative_to(self.home)), {}).get("keys", [])
        for retired_name, retired_url in (
            ("linear", "https://mcp.linear.app/mcp/readonly"),
            ("linear-write", "https://mcp.linear.app/mcp"),
        ):
            old = current.get("mcp_servers", {}).get(retired_name)
            owned = any(item.get("path", [])[:2] == ["mcp_servers", retired_name] for item in codex_state_keys)
            allowed_fields = {"url"} if retired_name == "linear" else {"url", "enabled"}
            matches_retired = (
                isinstance(old, dict)
                and old.get("url") == retired_url
                and set(old) <= allowed_fields
                and (retired_name != "linear-write" or old.get("enabled") is False)
            )
            if matches_retired:
                raw = re.sub(
                    rf'^\[mcp_servers\.(?:{re.escape(retired_name)}|"{re.escape(retired_name)}"|\'{re.escape(retired_name)}\')(?:\.[^\]]+)?\][^\n]*\n.*?(?=^\[|\Z)',
                    '', raw, flags=re.M | re.S,
                )
                if retired_name in tomllib.loads(raw).get("mcp_servers", {}):
                    raise ValueError(f"Complex {retired_name} MCP format: needs an explicit migration")
                retired_codex_mcps.append(retired_name)
            elif owned:
                if old is not None:
                    raise ValueError(f"Conflict: managed key modified: {path} (mcp_servers.{retired_name})")
                retired_codex_mcps.append(retired_name)
        lines = raw.splitlines(keepends=True)
        current = tomllib.loads(raw)
        if not isinstance(current.get("mcp_servers", {}), dict):
            raise ValueError("mcp_servers must be a table; configuration kept")
        for name, url in MCP.items():
            old = current.get("mcp_servers", {}).get(name)
            if old is not None and (not isinstance(old, dict) or old.get("url") != url):
                raise ValueError(f"Different local connection: {name}; kept")
            mod["set_key"](lines, f"mcp_servers.{name}", "url", json.dumps(url))
            keys[("mcp_servers", name, "url")] = True
        for name, spec in STDIO_MCP.items():
            old = current.get("mcp_servers", {}).get(name)
            if old is not None and (
                not isinstance(old, dict)
                or old.get("command") != spec["command"]
                or old.get("args") != spec["args"]
            ):
                raise ValueError(f"Different local connection: {name}; kept")
            mod["set_key"](lines, f"mcp_servers.{name}", "command", json.dumps(spec["command"]))
            mod["set_key"](lines, f"mcp_servers.{name}", "args", json.dumps(spec["args"]))
            keys[("mcp_servers", name, "command")] = True
            keys[("mcp_servers", name, "args")] = True
        raw = "".join(lines)
        keys[("mcp_servers", "component-atlas")] = MISSING
        for retired_name in retired_codex_mcps:
            keys[("mcp_servers", retired_name)] = MISSING
        self.merged(path, original, tomllib.loads(raw), keys, raw)
        self.skills("codex")

    def antigravity(self):
        # Lean Dec 2026 setup: global rules, on-demand skills, deterministic hooks,
        # and CLI settings. No persistent single-task custom agents under
        # ~/.gemini/config/agents/ (use Orchestrator + Skills + built-in research/browser).
        gemini = self.home / ".gemini"
        base = gemini / "config"
        self.asset(gemini / "AGENTS.md", file_value(instructions("antigravity", self.platform, self.root, self.local_rules())))
        legacy_agents = base / "AGENTS.md"
        legacy_rel = str(legacy_agents.relative_to(self.home))
        legacy_managed = legacy_rel in self.state and self.state[legacy_rel].get("value", {}).get("kind", "absent") != "absent"
        if legacy_managed:
            self.asset(legacy_agents, {"kind": "absent"})
        else:
            legacy_current = self.observe(legacy_agents)
            if legacy_current["kind"] in {"file", "link"} and self.recognized(legacy_agents, legacy_current):
                self.asset(legacy_agents, {"kind": "absent"}, legacy=True)
        hooks = hook_scripts(self.root)
        for name in ("ai-guard.py", "project-gate.py"):
            self.asset(base / "hooks" / name, file_value(hooks[name]))
        guard_cmd = hook_command(self.home, self.platform, "ai-guard.py", ".gemini/config/hooks")
        gate_cmd = hook_command(self.home, self.platform, "project-gate.py", ".gemini/config/hooks")
        hooks_path = base / "hooks.json"
        _, original = self.read_config(hooks_path)
        desired = copy.deepcopy(original)
        hook_keys = {
            ("ai-guard",): {
                "PreToolUse": [{"matcher": ANTIGRAVITY_GUARD_MATCHER,
                                "hooks": [{"type": "command", "command": guard_cmd, "timeout": 10}]}],
                "PreInvocation": [{"type": "command", "command": guard_cmd, "timeout": 5}],
            },
            ("project-gate",): {
                "SessionStart": [{"type": "command", "command": f"{gate_cmd} session-start", "timeout": 5}],
                "PostToolUse": [{"matcher": "^(write_file|edit_file)$",
                                 "hooks": [{"type": "command", "command": f"{gate_cmd} format", "timeout": 30}]}],
                "PreToolUse": [{"matcher": "^run_command$",
                                "hooks": [{"type": "command", "command": f"{gate_cmd} commit", "timeout": 30}]}],
                "Stop": [{"type": "command", "command": f"{gate_cmd} check", "timeout": 300}],
            },
        }
        owned_hooks = {tuple(item["path"]) for item in
                       self.state.get(str(hooks_path.relative_to(self.home)), {}).get("keys", [])}
        if self.platform == "linux":
            hook_keys[("notify",)] = {
                "Stop": [{"type": "command", "command": ANTIGRAVITY_NOTIFY, "timeout": 5}],
            }
        elif ("notify",) in owned_hooks:
            desired.pop("notify", None)
            hook_keys[("notify",)] = MISSING
        for route, value in hook_keys.items():
            if value is not MISSING:
                put(desired, route, value)
        self.merged(hooks_path, original, desired, hook_keys, json_text(desired))
        mcp_path = base / "mcp_config.json"
        _, original = self.read_config(mcp_path)
        desired = copy.deepcopy(original)
        servers = original.get("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError(f"mcpServers must be a JSON object: {mcp_path}")
        mcp_keys = {}
        for name, url in ANTIGRAVITY_MCP.items():
            route = ("mcpServers", name)
            old = get(original, route)
            if old != MISSING:
                urls = [old[field] for field in ("url", "serverUrl") if field in old] if isinstance(old, dict) else []
                if not isinstance(old, dict) or not urls or any(value != url for value in urls):
                    raise ValueError(f"Different local connection: {name}; kept, not replaced")
            mcp_keys[route + ("url",)] = url
            put(desired, route + ("url",), url)
        for name, spec in STDIO_MCP.items():
            route = ("mcpServers", name)
            old = get(original, route)
            if old != MISSING and (
                not isinstance(old, dict)
                or old.get("command") != spec["command"]
                or old.get("args") != spec["args"]
            ):
                raise ValueError(f"Different local connection: {name}; kept, not replaced")
            for field, value in spec.items():
                mcp_keys[route + (field,)] = value
                put(desired, route + (field,), value)
        old_linear = get(original, ("mcpServers", "linear"))
        linear_owned = any(
            item.get("path", [])[:2] == ["mcpServers", "linear"]
            for item in self.state.get(".gemini/config/mcp_config.json", {}).get("keys", [])
        ) or any(
            item.get("path", [])[:2] == ["mcpServers", "linear"]
            for item in self.state.get(str(mcp_path.relative_to(self.home)), {}).get("keys", [])
        )
        matches_retired_linear = (
            isinstance(old_linear, dict)
            and set(old_linear) <= {"url", "serverUrl"}
            and any(old_linear.get(field) == "https://mcp.linear.app/mcp/readonly" for field in ("url", "serverUrl"))
            and all(old_linear.get(field) == "https://mcp.linear.app/mcp/readonly" for field in ("url", "serverUrl") if field in old_linear)
        )
        if matches_retired_linear:
            desired.get("mcpServers", {}).pop("linear", None)
            mcp_keys[("mcpServers", "linear")] = MISSING
        elif linear_owned:
            if old_linear != MISSING:
                raise ValueError(f"Conflict: managed key modified: {mcp_path} (mcpServers.linear)")
            mcp_keys[("mcpServers", "linear")] = MISSING
        self.merged(mcp_path, original, desired, mcp_keys, json_text(desired))
        cli_path = self.home / ".gemini/antigravity-cli/settings.json"
        _, original = self.read_config(cli_path)
        desired = copy.deepcopy(original)
        cli_keys = dict(ANTIGRAVITY_CLI_KEYS)
        owned_cli = {tuple(item["path"]) for item in
                     self.state.get(str(cli_path.relative_to(self.home)), {}).get("keys", [])}
        for route, value in cli_keys.items():
            # Writing back a key the CLI omitted would only create drift on its next save.
            # The value check makes a stricter source value reach hosts where the CLI dropped the key.
            if (ANTIGRAVITY_CLI_IMPLICIT.get(route, MISSING) == value and route in owned_cli
                    and get(original, route) == MISSING):
                continue
            put(desired, route, value)
        for route, value in ANTIGRAVITY_CLI_DEFAULTS.items():
            if not owned_cli and get(original, route) == MISSING:
                put(desired, route, value)
        deny_read_rel = list(ANTIGRAVITY_DENY_READ_REL)
        if self.platform == "windows":
            deny_read_rel.extend(["AppData/Roaming/GitHub CLI/hosts.yml", "AppData/Roaming/antigravity/byok-secrets.json"])
        deny_rules = [f"read_file({norm_antigravity_path(self.home / rel)})" for rel in deny_read_rel]
        deny_rules += [f"write_file({norm_antigravity_path(self.home / rel)})" for rel in ANTIGRAVITY_DENY_WRITE_REL]
        wanted = [(("permissions", "deny"), rule) for rule in deny_rules]
        entries = self.managed_entries(cli_path, original, desired, wanted)
        self.merged(cli_path, original, desired, cli_keys, json_text(desired), ANTIGRAVITY_CLI_IMPLICIT)
        self.next_state[str(cli_path.relative_to(self.home))]["entries"] = entries
        self.skills("antigravity")

    def plan(self):
        for client in sorted(self.clients):
            getattr(self, client)()
        # The manifest is part of the same transaction, including its first creation.
        current = self.observe(self.state_path)
        desired = file_value(json_text(self.next_state))
        if not equivalent(current, desired):
            self.operations.append({"path": str(self.state_path), "before": current, "after": desired})
        return self.operations

    def validate_baselines(self):
        for name, before in self.baselines.items():
            path = Path(name)
            safe_path(path, self.home)
            if not equivalent(snapshot(path), before):
                raise ValueError(f"Concurrent change detected: {path}")

    def apply(self):
        self.validate_baselines()
        if not self.operations:
            return None
        backup = self.state_dir / "backups" / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        backup.mkdir(parents=True, mode=0o700)
        os.chmod(self.state_dir, 0o700)
        journal = {"home": str(self.home), "status": "prepared", "operations": self.operations}
        atomic_file(backup / "transaction.json", json_text(journal).encode())
        touched = []
        try:
            for operation in self.operations:
                path = Path(operation["path"])
                safe_path(path, self.home)
                if not equivalent(snapshot(path), operation["before"]):
                    raise ValueError(f"Concurrent change detected: {path}")
                touched.append(operation)
                restore(path, operation["after"])
                if not equivalent(snapshot(path), operation["after"]):
                    raise ValueError(f"Write verification failed: {path}")
            for name, expected in self.asset_expected.items():
                if not equivalent(snapshot(Path(name)), expected):
                    raise ValueError(f"Content verification failed: {name}")
            journal["status"] = "applied"
        except BaseException:
            journal["status"] = "rolled-back"
            for operation in reversed(touched):
                path = Path(operation["path"])
                try:
                    if equivalent(snapshot(path), operation["after"]):
                        restore(path, operation["before"])
                    elif not equivalent(snapshot(path), operation["before"]):
                        journal["status"] = "needs-recovery"
                except (OSError, ValueError):
                    journal["status"] = "needs-recovery"
            raise
        finally:
            atomic_file(backup / "transaction.json", json_text(journal).encode())
        return backup

    def rollback(self, backup: Path):
        expected = {self.state_dir / "backups", *(d / "backups" for d in self.legacy_state_dirs)}
        backup = backup.absolute()
        if backup.parent not in expected or backup.is_symlink():
            raise ValueError("The backup must belong to the selected HOME")
        journal_path = backup / "transaction.json"
        safe_path(journal_path, self.home)
        if journal_path.is_symlink():
            raise ValueError("The journal must be a regular file")
        journal = read_json(journal_path)
        if journal.get("home") != str(self.home) or journal.get("status") not in {
            "applied", "prepared", "failed", "needs-recovery", "rolling-back"
        }:
            raise ValueError("Backup not applicable or already restored")
        operations = journal["operations"]
        for item in operations:
            path = Path(item["path"])
            safe_path(path, self.home)
            current = snapshot(path)
            if not equivalent(current, item["after"]) and not equivalent(current, item["before"]):
                raise ValueError(f"Rollback blocked by a later change: {path}")
        journal["status"] = "rolling-back"
        atomic_file(journal_path, json_text(journal).encode())
        for item in reversed(operations):
            path = Path(item["path"])
            current = snapshot(path)
            if equivalent(current, item["before"]):
                continue
            if not equivalent(current, item["after"]):
                raise ValueError(f"Concurrent change during rollback: {path}")
            restore(path, item["before"])
        journal["status"] = "rolled-back"
        atomic_file(journal_path, json_text(journal).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan", "apply", "check", "rollback"])
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--platform", choices=["linux", "windows"], default="windows" if os.name == "nt" else "linux")
    parser.add_argument("--clients", default="all",
                        help="all, both (claude+codex), claude, codex, antigravity or a comma-separated list")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--adopt", action="store_true",
                        help="Adopt copies from an earlier deployment of this repo when the ledger is missing")
    parser.add_argument("--interactive", action="store_true",
                        help="Resolve conflicts interactively instead of aborting")
    parser.add_argument("--non-interactive", action="store_true",
                        help="Fail closed on any conflict without prompting")
    args = parser.parse_args()
    interactive = args.interactive and not args.non_interactive and args.mode == "apply" and sys.stdin.isatty()
    sync = Sync(args.home, args.platform, args.clients, adopt=args.adopt, interactive=interactive)
    lock = None
    try:
        if args.mode in {"apply", "rollback"}:
            sync.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            lock_path = sync.state_dir / "sync.lock"
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            lock = lock_path
            os.close(fd)
            sync = Sync(args.home, args.platform, args.clients, adopt=args.adopt, interactive=interactive)
        if args.mode == "rollback":
            if not args.backup:
                raise ValueError("rollback needs --backup")
            sync.rollback(args.backup)
            print("OK: rollback verified")
            return 0
        operations = sync.plan()
        if sync.state_source != sync.state_path:
            print(f"state: ledger carried over from {sync.state_source}")
        for adopted in sync.adopted:
            print(f"adopt: {adopted}")
        for skipped in sync.skipped:
            print(f"skip: {skipped}")
        for operation in operations:
            print(f"{operation['before']['kind']} -> {operation['after']['kind']}: {operation['path']}")
        if args.mode == "apply":
            backup = sync.apply()
            if backup:
                print(f"Private backup: {backup}")
            else:
                print("OK: no changes")
        else:
            print(f"Pending: {len(operations)}")
        return 1 if args.mode == "check" and operations else 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        # JSON/TOML parser exception strings can include data; report type only.
        if isinstance(error, (json.JSONDecodeError, tomllib.TOMLDecodeError)):
            print(f"ERROR: invalid configuration ({type(error).__name__})", file=sys.stderr)
        else:
            print(f"ERROR: {error}", file=sys.stderr)
        return 2
    finally:
        if lock is not None and lock.exists():
            lock.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
