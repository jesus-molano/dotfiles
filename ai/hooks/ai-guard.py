#!/usr/bin/env python3
"""PreToolUse guard: deterministic anti-accident guardrails for irreversible actions and secret reads.

This hook is not an OS sandbox against arbitrary code or obfuscation (indirect
reads such as `python3 -c` or shell variable expansion are outside its threat
model). Real secret isolation relies on `with-secrets` and server-side GitHub
Rulesets.

Claude Code and Codex send snake_case JSON on stdin and block on exit 2 + stderr.
Antigravity sends camelCase protojson (`hookEventName`, `toolCall`) and blocks on
exit 0 with `{"decision": "deny", "reason": "..."}` on stdout (non-zero exits fail
open in Antigravity user hooks).

Checks parsed commands and tool paths only (fail-closed when syntax cannot be
parsed), so commit messages, grep/sed regexes, `--env-file`, and cross-provider
review diffs do not trigger false positives:
- Git publication: blocks direct push to `main`/`master`/`development` (tracking
  `git switch`/`checkout` targets earlier in the same command), `--force`/`-f`,
  `--mirror`, `--delete`, `--tags`, `--all`, `--prune`, `--follow-tags`, `--no-verify`,
  `+ref`/`:ref`, wildcards, tags, multiple refspecs, and `core.hooksPath` overrides.
  Allows `--force-with-lease` and `--force-if-includes` on feature branches plus
  benign flags and wrappers.
- GitHub CLI & T3 MCP: blocks `gh repo delete`, `gh repo edit --visibility public`,
  all `gh pr merge` calls, PR merge/auto-merge and destructive repo/ref `gh api`
  calls (REST and GraphQL), `gh auth token`, and `pull_request_merge` MCP calls.
- Filesystem & disks: blocks `stow` globs, recursive `rm` of `/`, `..`, `$HOME`,
  `~/.dotfiles`, `.git`, or top-level user directories under `$HOME`,
  `find <root> -delete`, `mkfs*`/`mke2fs`/`wipefs`, and `dd` writing to block
  devices under `/dev/`.
- Secrets: blocks direct reads of `.env*` (except safe templates), credential stores
  (including T3 `antigravity-oauth-token`), `op read/inject/item/document`, and
  `git credential fill/get`. T3 `request_secret` (`secrets/files/<32hex>`) files are
  allowed strictly as stdin or `$(cat <file>)` input to a consuming command.
"""
from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

MAX_DEPTH = 8
INTEGRATION_BRANCHES = {"main", "master", "development"}
PUSH_BLOCK_FLAGS = {
    "-f", "--force", "--mirror", "--delete", "-d", "--tags", "--all",
    "--prune", "--follow-tags", "--no-verify",
}
PUSH_VALUE_FLAGS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
BRANCH = r"(?!refs/)(?![-.])[\w./-]+"
TAG_NAME = re.compile(r"v?\d+(?:\.\d+)+(?:[-+.][\w.-]*)?", re.I)
PUSH_CONFIG = re.compile(r"remote\..+\.(mirror|push|pushurl|receivepack)|url\..+\.pushinsteadof|push\..+", re.I)
PUSH_ALIASES = {
    "gp", "gpd", "gpf", "gpf!", "gpoat", "gpod", "gpristine", "gpsup", "gpsupf",
    "gpu", "gpv", "ggpush", "ggp", "ggf", "ggfl", "ggpnp",
}

DOTENV = re.compile(r"(^|/)\.env(\.[^/]*)?$")
CREDENTIAL = re.compile(
    r"(^|/)\.claude\.json(\.[^/]*)?$"
    r"|(\.claude|CLAUDE_CONFIG_DIR)\}?/\.credentials\.json$"
    r"|(\.codex|CODEX_HOME)\}?/auth\.json$"
    r"|(^|/)(?:\.config|\.gemini|(?i:(?:%appdata%|appdata(?:/roaming)?)))/(?i:antigravity/byok-secrets\.json)$"
    r"|(?i:\.t3|t3code_home)\}?/(?i:userdata/(?:secrets|clerk))(/|$)"
    r"|(?i:\.t3|t3code_home)\}?/(?i:userdata/providers)/(?:[^/]+/)*[^/]*(?:oauth|token|credentials)[^/]*$"
    r"|(?i:\.t3|t3code_home)\}?/(?i:service\.env)$"
    r"|(^|/)(?i:\.grokbot)/(?:[^/]+/)*[^/]*(?i:credential|connection|secret|token|auth)[^/]*$"
    r"|(^|/)(?i:local-exec-daemon-(?:credential|connection)|sand-secrets)\.json$"
    r"|(^|/)(?i:grok bot)/(?:[^/]+/)*(?:(?i:(?:sand|user|box)-secrets[^/]*\.json)|(?i:cookies(?:-journal)?)|(?i:trust tokens(?:-journal)?))$"
    r"|(^|/)t3-updates/(?:secret|url)$"
    r"|(^|/)secrets/files/[0-9a-f]{32}$"
    r"|(^|/)(?:gh|(?:(?i:github)\s+)?(?i:cli))/hosts\.yml$|GH_CONFIG_DIR\}?/hosts\.yml$"
    r"|(^|/)\.git-credentials$|(^|/)\.(aws|gnupg)(/|$)|(^|/)\.ssh(/(?!.*\.pub$)|$)"
)
SAFE_SECRET_SUFFIXES = (".example", ".template", ".sample", ".dist", ".schema", ".test")
CREDENTIAL_SAMPLES = (
    ".claude.json", ".claude/.credentials.json", ".codex/auth.json",
    ".config/antigravity/byok-secrets.json", "appdata/roaming/antigravity/byok-secrets.json",
    "appdata/antigravity/byok-secrets.json", ".gemini/antigravity/byok-secrets.json",
    ".t3/userdata/secrets", ".t3/userdata/clerk", ".t3/service.env",
    ".t3/userdata/secrets/tokens.json", ".t3/userdata/clerk/session.json",
    ".t3/userdata/secrets/files/0123456789abcdef0123456789abcdef",
    ".t3/userdata/providers/antigravity/hash/antigravity-acp/antigravity-oauth-token",
    ".grokbot/local-exec-daemon-credential.json",
    ".grokbot/local-exec-daemon-connection.json",
    ".config/Grok Bot/sand-secrets.json",
    ".config/Grok Bot/Cookies",
    "t3-updates/secret", "t3-updates/url",
    "gh/hosts.yml", ".git-credentials", ".aws/credentials", ".gnupg/pubring.kbx",
    ".ssh/id_ed25519",
)
CREDENTIAL_PARENT_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.claude|\.codex|\.grokbot"
    r"|(?i:\.t3|t3code_home)\}?/(?i:userdata/(?:secrets|clerk|providers))"
    r"|gh|github cli|antigravity|grok bot|t3-updates)(?:/|$)",
    re.I,
)
SENSITIVE_GREP_ROOT_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.grokbot|grok bot|t3-updates"
    r"|(?i:\.t3|t3code_home)\}?/(?i:userdata/(?:secrets|clerk|providers)))(?:/|$)",
    re.I,
)
SECRET_WILDCARD_HINTS = ("env", "oauth", "token", "cred", "secret", "auth", "hosts", "byok", "service")
TOP_LEVEL_HOME_DIRS = {
    "documents", "desktop", "downloads", "pictures", "music", "videos",
    "projects", "dev", "work", ".config", ".local", ".ssh", ".gnupg",
    ".claude", ".codex", ".gemini", ".t3", ".grokbot", ".engram", ".dotfiles",
}

T3_SECRET_FILE = re.compile(
    r"^(?:\$\{?T3CODE_HOME\}?|(?:~|\$HOME|\$\{HOME\}|/[^/\s*?[\]{}'\"]+(?:/[^/\s*?[\]{}'\"]+)*)/\.t3)"
    r"/userdata/secrets/files/[0-9a-f]{32}$"
)
# Programs that display, copy or inspect secret content rather than consuming it for auth.
SECRET_DISPLAY_PROGRAMS = {
    "cat", "head", "tail", "less", "more", "bat", "nl", "od", "xxd", "hexdump",
    "strings", "base64", "tee", "cp", "mv", "install", "sort", "uniq", "cut",
    "grep", "egrep", "fgrep", "rg", "sed", "awk", "echo", "printf", "print",
    "jq", "yq", "dd", "tac", "diff", "cmp", "paste", "column", "rev", "fold",
    "vim", "nvim", "micro", "nano", "bash", "sh", "zsh", "dash", "ksh", "fish",
    "python", "python3", "node", "ruby", "perl", "source", ".",
}
OP_READS = {"read", "inject", "item", "document"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "fish"}
WRAPPERS = {
    "sudo", "doas", "run0", "pkexec", "command", "builtin", "exec", "env", "nice",
    "ionice", "time", "nohup", "setsid", "stdbuf", "timeout", "xargs", "watch",
    "flock", "noglob", "nocorrect", "-", "with-secrets", "unbuffer", "chronic",
    "busybox", "systemd-run", "strace", "ltrace",
}
WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "--user", "-g", "--group", "-C", "--close-from", "-h", "--host", "-p", "--prompt", "-r", "--role", "-t", "--type", "-U", "--other-user"},
    "doas": {"-u", "-C"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string", "-a", "--argv0"},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "stdbuf": {"-i", "--input", "-o", "--output", "-e", "--error"},
    "xargs": {"-n", "--max-args", "-I", "-i", "-d", "--delimiter", "-L", "--max-lines", "-P", "--max-procs", "-s", "--max-chars", "-E", "--eof", "-a", "--arg-file"},
    "watch": {"-n", "--interval"},
    "flock": {"-w", "--wait", "-E", "--conflict-exit-code"},
    "systemd-run": {"-u", "--unit", "-p", "--property", "-E", "--setenv", "--uid", "--gid"},
}
SECRET_WRAPPER_CHECK_PROGRAMS = SECRET_DISPLAY_PROGRAMS | {"git", "curl", "wget", "scp", "rsync", "sftp"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
RESERVED = {
    "!", "if", "then", "elif", "else", "fi", "do", "done", "while", "until",
    "case", "esac", "for", "foreach", "select", "coproc", "always",
}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=.*", re.S)
NAMES_ONLY = {
    "echo", "printf", "print", "touch", "ls", "stat", "du", "test", "[", "[[",
    "chmod", "mkdir", "test-path", "write-host", "write-output",
    "realpath", "readlink", "basename", "dirname", "file", "wc", "chown", "ln",
    "fd", "eza", "exa", "tree", "rm", "unlink", "ssh-add",
}
WRITERS = {"set-content", "add-content", "new-item", "out-file"}
ECHOES = {"echo", "printf", "print"}
# Per-program flags whose immediate argument is a secret path/glob (never boolean flags like grep -i/-F).
PROGRAM_SECRET_VALUE_FLAGS = {
    "grep": {"-f", "--file", "--include"},
    "egrep": {"-f", "--file", "--include"},
    "fgrep": {"-f", "--file", "--include"},
    "rg": {"-f", "--file", "-g", "--glob"},
    "sed": {"-f", "--file"},
    "awk": {"-f", "--file"},
    "curl": {"-d", "--data", "--data-binary", "--data-raw", "-F", "--form", "--upload-file", "-T"},
    "wget": {"--post-file"},
}
PROGRAM_SKIP_VALUE_FLAGS = {
    "grep": {"-A", "-B", "-C", "-m", "--max-count", "--after-context", "--before-context", "--context", "--color", "--colour", "--label", "--exclude-dir"},
    "egrep": {"-A", "-B", "-C", "-m", "--max-count", "--after-context", "--before-context", "--context", "--color", "--colour", "--label", "--exclude-dir"},
    "fgrep": {"-A", "-B", "-C", "-m", "--max-count", "--after-context", "--before-context", "--context", "--color", "--colour", "--label", "--exclude-dir"},
    "rg": {"-A", "-B", "-C", "-m", "--max-count", "-t", "--type", "-T", "--type-not", "-M", "--max-columns", "-j", "--threads", "--max-depth", "--color"},
    "jq": {"--indent"},
    "yq": {"--indent"},
    "ssh": {"-i"},
    "scp": {"-i"},
}
PROGRAM_SKIP_TWO_VALUE_FLAGS = {
    "jq": {"--arg", "--argjson", "--slurpfile", "--rawfile"},
    "yq": {"--arg"},
}
SCRIPT_FILE_FLAGS = {"-f", "--file"}
NEGATABLE_GLOB_FLAGS = {"-g", "--glob", "--include"}
MESSAGE_VALUE_FLAGS = {"--message", "--body", "--title", "--notes"}
SKIP_OPTION_PREFIXES = ("--env-file=", "--exclude=")
SKIP_OPTION_VALUE_FLAGS = {"--env-file", "--exclude"}

SECRET_REASON = "secret files (.env*) and credential stores are never read or shown; use with-secrets"
PLAIN_PUSH = "git push cannot force, delete, push tags, push multiple refs, or target main/master/development"
INTEGRATION_PUSH = "direct push to main/master/development is blocked; push a feature branch"
ALIAS_REASON = "zsh git aliases hide what they push or reset; write the git command itself"
MERGE_REASON = "pull request merges are performed by the user"


def normalize_guard_path(path: str) -> str:
    target = path.replace("\\", "/")
    if target:
        target = re.sub(r"^/{2,}", "/", posixpath.normpath(target))
    return target.lower() if os.name == "nt" else target


def resolve_real_path(raw: str, base_dir: str | None = None) -> str:
    home = normalize_guard_path(os.path.expanduser("~"))
    flat = raw.replace("\\", "/")
    prefixes = (
        ("~", home), ("$HOME", home), ("${HOME}", home),
        ("$T3CODE_HOME", normalize_guard_path(os.environ.get("T3CODE_HOME") or f"{home}/.t3")),
        ("${T3CODE_HOME}", normalize_guard_path(os.environ.get("T3CODE_HOME") or f"{home}/.t3")),
        ("$CLAUDE_CONFIG_DIR", normalize_guard_path(os.environ.get("CLAUDE_CONFIG_DIR") or f"{home}/.claude")),
        ("${CLAUDE_CONFIG_DIR}", normalize_guard_path(os.environ.get("CLAUDE_CONFIG_DIR") or f"{home}/.claude")),
        ("$CODEX_HOME", normalize_guard_path(os.environ.get("CODEX_HOME") or f"{home}/.codex")),
        ("${CODEX_HOME}", normalize_guard_path(os.environ.get("CODEX_HOME") or f"{home}/.codex")),
        ("$GH_CONFIG_DIR", normalize_guard_path(os.environ.get("GH_CONFIG_DIR") or f"{home}/.config/gh")),
        ("${GH_CONFIG_DIR}", normalize_guard_path(os.environ.get("GH_CONFIG_DIR") or f"{home}/.config/gh")),
    )
    expanded = flat
    for prefix, target in prefixes:
        if flat == prefix:
            expanded = target
            break
        if flat.startswith(prefix + "/"):
            expanded = f"{target.rstrip('/')}/{flat[len(prefix) + 1:]}"
            break
    if not expanded.startswith("/") and not re.match(r"^[A-Za-z]:/", expanded):
        root = base_dir if base_dir is not None else normalize_guard_path(os.getcwd())
        expanded = f"{root.rstrip('/')}/{expanded}"
    return normalize_guard_path(expanded)


def expand_braces(word: str, limit: int = 32) -> list[str]:
    if word.count("{") > 8:
        return [word]
    pending, found = [word], []
    while pending and len(found) < limit:
        current = pending.pop()
        match = re.search(r"\{([^{}]*,[^{}]*)\}", current)
        if not match:
            found.append(current)
            continue
        pending += [current[:match.start()] + part + current[match.end():] for part in match.group(1).split(",")]
    return found or [word]


def glob_matches(pattern: str, sample: str) -> bool:
    parts, names = pattern.split("/"), sample.split("/")
    return len(parts) >= len(names) and all(
        (name[:1] != "." or part[:1] == ".") and fnmatch.fnmatchcase(name, part)
        for part, name in zip(parts[-len(names):], names)
    )


def _wildcard_targets_secret(norm: str) -> bool:
    """Only treat a glob as secret when it spells a hint or sits inside a credential dir."""
    last = norm.rsplit("/", 1)[-1]
    lower = last.lower()
    parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
    in_cred_dir = bool(parent and CREDENTIAL_PARENT_RE.search(parent))
    if in_cred_dir:
        return True
    if any(hint in lower for hint in SECRET_WILDCARD_HINTS):
        return True
    # Catch obfuscated dotenv globs such as `.en?`, `.[e]nv`, `.e*`, while ignoring `.*` or `*/*`.
    if re.fullmatch(r"\.(?:e|\[\^?e\]?)(?:n|\[\^?n\]?)?(?:v|\[\^?v\]?)?[*?\]]*", lower) and len(lower) >= 3:
        return True
    return False


def secret_kind(token: str, wildcards: bool = True) -> str | None:
    """Return 'credential' or 'dotenv' when token references a secret path."""
    kinds = set()
    cwd = None
    for name in expand_braces(token):
        if name.endswith(SAFE_SECRET_SUFFIXES):
            continue
        flat = name.replace("\\", "/")
        # Strip git revision prefix such as `HEAD:.env`.
        if re.match(r"^(?:HEAD|[0-9a-f]{7,40}|@):", flat, re.I):
            flat = flat.split(":", 1)[1]
        norm = posixpath.normpath(flat) if "/" in flat else flat
        has_glob = bool(re.search(r"[*?[]", norm))
        if CREDENTIAL.search(norm):
            kinds.add("credential")
            continue
        if DOTENV.search(norm):
            kinds.add("dotenv")
            continue
        if wildcards and has_glob and _wildcard_targets_secret(norm):
            if any(glob_matches(norm, s) for s in CREDENTIAL_SAMPLES):
                kinds.add("credential")
                continue
            last = norm.rsplit("/", 1)[-1].lower()
            if last.startswith((".env", ".en", ".e*", ".[e]")) or "env" in last:
                kinds.add("dotenv")
                continue
        if (
            flat and not flat.startswith(("-", "/", "~", "$", "%"))
            and not re.match(r"^[A-Za-z]:/", flat)
        ):
            if cwd is None:
                cwd = normalize_guard_path(os.getcwd())
            resolved = normalize_guard_path(f"{cwd.rstrip('/')}/{norm}")
            if resolved.endswith(SAFE_SECRET_SUFFIXES):
                continue
            if CREDENTIAL.search(resolved):
                kinds.add("credential")
            elif DOTENV.search(resolved):
                kinds.add("dotenv")
            elif wildcards and has_glob and _wildcard_targets_secret(resolved):
                if any(glob_matches(resolved, s) for s in CREDENTIAL_SAMPLES if s.startswith(".")):
                    kinds.add("credential")
    return "credential" if "credential" in kinds else "dotenv" if kinds else None


def is_t3_secret_file(word: str) -> bool:
    flat = word.replace("\\", "/")
    if "$(…)" in flat or ".." in flat.split("/"):
        return False
    return bool(T3_SECRET_FILE.fullmatch(flat))


def is_destructive_path(word: str, *, allow_top_home: bool = False) -> bool:
    """True for /, /*, parent traversal (..), .git, $HOME, ~/.dotfiles, or top-level HOME folders (and their /* globs)."""
    home = normalize_guard_path(os.path.expanduser("~")).rstrip("/")
    dotfiles = normalize_guard_path(os.environ.get("DOTFILES_DIR", f"{home}/.dotfiles")).rstrip("/")
    raw = re.sub(r"^\$\{HOME[^}]*\}", "$HOME", word.replace("\\", "/")).rstrip("/") or "/"
    if raw in {"/", "/*", "~", "~/*", "$HOME", "$HOME/*", "${HOME}", "${HOME}/*", "C:", "C:/", "..", "../.."}:
        return True
    # Strip trailing wildcard (`~/Documents/*` -> `~/Documents`) before resolving.
    base_word = re.sub(r"/+\*+$", "", word.replace("\\", "/")).rstrip("/") or "/"
    if base_word in {".git", "./.git"} or base_word.endswith("/.git"):
        return True
    resolved = resolve_real_path(base_word).rstrip("/") or "/"
    if resolved in {"/", dotfiles} or resolved == home or resolved.endswith("/.git"):
        return True
    if home.startswith(resolved + "/"):
        return True
    if re.fullmatch(r"\.\.(?:/\.\.)*(?:/\*+)?", raw):
        return True
    if not allow_top_home and resolved.startswith(home + "/"):
        rel = resolved[len(home) + 1:]
        if "/" not in rel and rel.lower() in TOP_LEVEL_HOME_DIRS:
            return True
    return False


# --- POSIX shell parser --------------------------------------------------------------------------

WORD_END = set(" \t\r\n;&|()<>")
REDIRECTIONS = ("&>>", "<<<", "<<-", "&>", ">>", ">|", ">!", "<>", "<&", ">&", "<<", "<", ">")
OPERATORS = (";;&", ";;", ";&", "&&", "||", "|&", "&|", "&!", ";", "&", "|", "(", ")", "\n")


def ansi_c(body: str) -> str:
    simple = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v"}

    def decode(match: re.Match) -> str:
        code = match.group(1)
        if code[0] in "xuU":
            return chr(int(code[1:], 16))
        if code[0] in "01234567":
            return chr(int(code, 8))
        if code[0] == "c":
            return chr(ord(code[1]) & 31)
        return simple.get(code, code)

    return re.sub(
        r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)",
        decode, body, flags=re.S,
    )


class Simple:
    def __init__(self, nested: bool = False) -> None:
        self.words: list[str] = []
        self.writes: list[str] = []
        self.reads: list[tuple[str, str]] = []
        self.stdin: list[list[str]] = []
        self.inherited = 0
        self.piped = False
        self.nested = nested
        self.sub_commands: list[Simple] = []  # commands inside `$(...)` attached to this command


class ShellParser:
    def __init__(self, text: str, level: int = 0) -> None:
        self.text, self.level, self.commands = text, level, []

    def parse(self) -> list[Simple]:
        self.block(0, None)
        return self.commands

    def block(self, i: int, closer: str | None) -> int:
        text, tokens, heredocs, depth, cases, start = self.text, [], [], 0, 0, True
        while i < len(text):
            ch = text[i]
            if ch == "\\" and text.startswith("\n", i + 1):
                i += 2
            elif ch in " \t\r":
                i += 1
            elif ch == "#":
                end = text.find("\n", i)
                i = len(text) if end < 0 else end
            elif ch == "\n":
                tokens.append(("op", "\n"))
                i, heredocs, start = self.heredoc_bodies(i + 1, heredocs), [], True
            elif ch == ")" and closer and not depth and not cases:
                self.group(tokens, True)
                return i + 1
            elif start and text.startswith("((", i) and (end := self.arithmetic(i + 2)):
                i = end
            elif text.startswith(("<(", ">("), i):
                value, i, subs = self.word(i)
                tokens.append(("word", value, subs))
                start = False
            elif op := next((r for r in REDIRECTIONS if text.startswith(r, i)), None):
                i += len(op)
                if op in ("<<", "<<-"):
                    while i < len(text) and text[i] in " \t":
                        i += 1
                    word_start = i
                    if i < len(text) and text[i] not in WORD_END:
                        delimiter, i, _ = self.word(i)
                    else:
                        delimiter = ""
                    holder: list[str] = []
                    heredocs.append((holder, delimiter, op == "<<-", not re.search(r"['\"\\]", text[word_start:i])))
                    tokens.append(("heredoc", holder))
                else:
                    tokens.append(("redir", op))
            elif op := next((o for o in OPERATORS if text.startswith(o, i)), None):
                if not (cases and op in "()"):
                    depth = max(0, depth + (op == "(") - (op == ")"))
                tokens.append(("op", op))
                i, start = i + len(op), True
            else:
                word_start = i
                value, i, subs = self.word(i)
                raw = text[word_start:i]
                if raw in ("{", "}"):
                    tokens.append(("op", raw))
                    start = True
                elif not (i < len(text) and text[i] in "<>" and re.fullmatch(r"\d+|\{\w+\}", raw)):
                    if start and raw in ("case", "esac"):
                        cases = cases + 1 if raw == "case" else max(0, cases - 1)
                    tokens.append(("word", value, subs))
                    start = False
        if closer:
            raise ValueError("unterminated substitution")
        self.group(tokens, self.level > 0)
        return i

    def group(self, tokens: list, nested: bool) -> None:
        command, pending = Simple(nested), None
        for token in tokens:
            kind = token[0]
            if kind == "redir":
                pending = token[1]
            elif kind == "heredoc":
                command.stdin.append(token[1])
            elif kind == "word" and pending:
                value = token[1]
                command.sub_commands.extend(token[2])
                if pending in ("<", "<>"):
                    command.reads.append((pending, value))
                elif pending == "<<<":
                    command.stdin.append([value])
                elif pending != "<&":
                    command.writes.append(value)
                pending = None
            elif kind == "word":
                command.words.append(token[1])
                command.sub_commands.extend(token[2])
            else:
                op = token[1]
                command.piped = op in ("|", "|&")
                if command.words or command.stdin or command.writes or command.reads:
                    self.commands.append(command)
                follow = Simple(nested)
                if command.piped:
                    follow.stdin = list(command.stdin)
                    if command.words and os.path.basename(command.words[0]) in ECHOES:
                        follow.stdin.append([" ".join(command.words[1:])])
                    follow.inherited = len(follow.stdin)
                command = follow
        if command.words or command.stdin or command.writes or command.reads:
            self.commands.append(command)

    def heredoc_bodies(self, i: int, pending: list) -> int:
        text = self.text
        for holder, delimiter, strip_tabs, expands in pending:
            start, lines = i, []
            while i < len(text):
                end = text.find("\n", i)
                end = len(text) if end < 0 else end
                line, i = text[i:end], end + 1
                if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                    break
                lines.append(line)
            body = "\n".join(lines)
            if expands:
                sub = ShellParser(body, self.level + 1)
                sub.expansions()
                self.commands += sub.commands
            holder.append(body)
        return min(i, len(text))

    def expansions(self) -> None:
        i = 0
        while i < len(self.text):
            if self.text[i] == "\\":
                i += 2
            elif self.text[i] in "$`":
                _, i, _ = self.expansion(i)
            else:
                i += 1

    def arithmetic(self, i: int) -> int | None:
        text, depth = self.text, 0
        while i < len(text):
            if text[i] in "$`":
                _, i, _ = self.expansion(i)
                continue
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                if not depth:
                    return i + 2 if text.startswith("))", i) else None
                depth -= 1
            i += 1
        return None

    def word(self, i: int) -> tuple[str, int, list[Simple]]:
        text, out, subs = self.text, [], []
        if text.startswith(("<(", ">(", "=("), i):
            before = len(self.commands)
            end = self.block(i + 2, ")")
            return "$(…)", end, self.commands[before:]
        while i < len(text) and text[i] not in WORD_END:
            ch = text[i]
            if ch == "\\":
                if not text.startswith("\n", i + 1):
                    out.append(text[i + 1:i + 2])
                i += 2
            elif ch == "'":
                end = text.find("'", i + 1)
                if end < 0:
                    raise ValueError("unterminated quote")
                out.append(text[i + 1:end])
                i = end + 1
            elif text.startswith("$'", i):
                end = i + 2
                while end < len(text) and text[end] != "'":
                    end += 2 if text[end] == "\\" else 1
                if end >= len(text):
                    raise ValueError("unterminated quote")
                out.append(ansi_c(text[i + 2:end]))
                i = end + 1
            elif ch == '"' or text.startswith('$"', i):
                value, i, inner_subs = self.double_quoted(i + (2 if ch == "$" else 1))
                out.append(value)
                subs.extend(inner_subs)
            elif ch in "$`":
                value, i, inner_subs = self.expansion(i)
                out.append(value)
                subs.extend(inner_subs)
            else:
                out.append(ch)
                i += 1
        return "".join(out), i, subs

    def double_quoted(self, i: int) -> tuple[str, int, list[Simple]]:
        text, out, subs = self.text, [], []
        while i < len(text):
            ch = text[i]
            if ch == '"':
                return "".join(out), i + 1, subs
            if ch == "\\" and i + 1 < len(text):
                if text[i + 1] != "\n":
                    out.append(text[i + 1] if text[i + 1] in '$`"\\' else text[i:i + 2])
                i += 2
            elif ch in "$`":
                value, i, inner_subs = self.expansion(i)
                out.append(value)
                subs.extend(inner_subs)
            else:
                out.append(ch)
                i += 1
        raise ValueError("unterminated double quote")

    def expansion(self, i: int) -> tuple[str, int, list[Simple]]:
        text = self.text
        if text[i] == "`":
            end, body = i + 1, []
            while end < len(text) and text[end] != "`":
                if text[end] == "\\" and text[end + 1:end + 2] in ("$", "`", "\\"):
                    end += 1
                body.append(text[end])
                end += 1
            if end >= len(text):
                raise ValueError("unterminated backtick")
            sub = ShellParser("".join(body), self.level + 1)
            parsed = sub.parse()
            self.commands += parsed
            return "$(…)", end + 1, parsed
        if text.startswith("$((", i) and (end := self.arithmetic(i + 3)):
            return "$(…)", end, []
        if text.startswith("$(", i):
            before = len(self.commands)
            end = self.block(i + 2, ")")
            return "$(…)", end, self.commands[before:]
        if not text.startswith("${", i):
            return "$", i + 1, []
        out, end, depth, subs = ["${"], i + 2, 1, []
        while end < len(text):
            ch = text[end]
            if ch == "\\":
                out.append(text[end:end + 2])
                end += 2
            elif ch == "'":
                close = text.find("'", end + 1)
                if close < 0:
                    raise ValueError("unterminated quote")
                out.append(text[end + 1:close])
                end = close + 1
            elif ch == '"':
                value, end, inner_subs = self.double_quoted(end + 1)
                out.append(value)
                subs.extend(inner_subs)
            elif ch in "$`":
                value, end, inner_subs = self.expansion(end)
                out.append(value)
                subs.extend(inner_subs)
            else:
                depth += (ch == "{") - (ch == "}")
                out.append(ch)
                end += 1
                if not depth:
                    return "".join(out), end, subs
        raise ValueError("unterminated ${")


# --- Command checks ------------------------------------------------------------------------------

def command_start(words: list[str]) -> list[str]:
    index = 0
    while index < len(words):
        if words[index] in RESERVED:
            index += 1
        elif words[index] in ("function", "repeat"):
            index += 2
        elif ASSIGNMENT.fullmatch(words[index]):
            index += 1
        else:
            break
    return words[index:]


def candidates(words: list[str]) -> list[int]:
    first = command_start(words)
    if not first:
        return []
    program = os.path.basename(first[0])
    if program in WRAPPERS:
        start = 1
    elif program == "op" and first[1:2] == ["run"]:
        start = 2
    elif program == "find":
        start = next((i + 1 for i, word in enumerate(first) if word in FIND_EXEC), len(first))
    else:
        start = len(first)
    found = [len(words) - len(first)]
    for index in range(start, len(first)):
        if not first[index].startswith("-") and (rest := command_start(first[index:])):
            found.append(len(words) - len(rest))
    return found


def _first_real_program(words: list[str]) -> str | None:
    """Return the first real executable after skipping leading wrappers and their value options."""
    rest = command_start(words)
    last_wrapper: str | None = None
    while rest:
        prog = os.path.basename(rest[0]).lower()
        if prog == "op" and rest[1:2] == ["run"]:
            last_wrapper = prog
            i = 2
            while i < len(rest) and rest[i] != "--":
                i += 1
            rest = command_start(rest[i + 1:]) if i < len(rest) else []
            continue
        if prog not in WRAPPERS:
            return prog
        last_wrapper = prog
        value_flags = WRAPPER_VALUE_FLAGS.get(prog, set())
        i = 1
        while i < len(rest):
            arg = rest[i]
            if arg == "--":
                i += 1
                break
            if arg in value_flags:
                i += 2
                continue
            if arg.startswith("-"):
                i += 1
                continue
            if prog == "timeout":
                i += 1
                break
            if ASSIGNMENT.fullmatch(arg):
                i += 1
                continue
            break
        rest = command_start(rest[i:])
    return last_wrapper


def _t3_secret_cat_for_consumer(commands: list[Simple]) -> set[int]:
    """Allow `$(cat /t3/secrets/files/<32hex>)` when consumed directly by a non-display command."""
    allowed: set[int] = set()
    for parent in commands:
        if not parent.sub_commands:
            continue
        prog = _first_real_program(parent.words)
        if not prog or prog in SECRET_DISPLAY_PROGRAMS:
            continue
        for sub in parent.sub_commands:
            sub_first = command_start(sub.words)
            if len(sub_first) == 2 and os.path.basename(sub_first[0]) == "cat" and is_t3_secret_file(sub_first[1]):
                allowed.add(id(sub))
    return allowed


def _cwd_changed(words: list[str]) -> bool:
    return bool(words) and os.path.basename(words[0]).lower() in {
        "cd", "pushd", "popd", "sl", "set-location", "push-location", "pop-location",
    }


def _switched_branch(words: list[str]) -> str | None:
    """Return the target branch of `git switch`/`checkout`, '-' if ambiguous, or None."""
    if not words or os.path.basename(words[0]).lower() != "git":
        return None
    options, sub, args = git_parts(words)
    if sub not in {"switch", "checkout"}:
        return None
    if any(opt == "-C" or opt.startswith("-C") for opt in options):
        return None
    create_flags = {"-c", "-C", "--create", "--force-create", "--orphan"} if sub == "switch" else {"-b", "-B", "--orphan"}
    value_flags = {"--conflict"} if sub == "switch" else {"-U", "--unified", "--conflict", "--pathspec-from-file"}
    before_sep = args[:args.index("--")] if "--" in args else args
    saw_track = any(arg in {"-t", "--track"} or arg.startswith("--track=") for arg in before_sep)
    if sub == "checkout":
        i = 0
        while i < len(args):
            arg = args[i]
            if arg == "--":
                break
            if arg in create_flags:
                if i + 1 < len(args):
                    target = args[i + 1]
                    return "-" if target == "-" else target.removeprefix("refs/heads/")
                return "-"
            if arg.startswith("--orphan="):
                target = arg.split("=", 1)[1]
                return "-" if target == "-" else target.removeprefix("refs/heads/")
            if arg in value_flags:
                i += 2
                continue
            i += 1
        if "--" in args:
            return None
        positionals: list[str] = []
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in value_flags:
                i += 2
                continue
            if arg == "-" or not arg.startswith("-"):
                positionals.append(arg)
            i += 1
        if len(positionals) != 1:
            return None
        target = positionals[0]
        if target == "-":
            return "-"
        if target == "HEAD":
            return None
        if saw_track and "/" in target:
            return target.split("/", 1)[1]
        is_tracked_file = False
        if not os.path.exists(target):
            try:
                tracked = subprocess.run(
                    ["git", "ls-files", "--error-unmatch", "--", target],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=3,
                )
                is_tracked_file = tracked.returncode == 0
            except (OSError, subprocess.SubprocessError):
                is_tracked_file = False
        if os.path.exists(target) or is_tracked_file:
            try:
                found = subprocess.run(
                    ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{target}"],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=3,
                )
            except (OSError, subprocess.SubprocessError):
                return None
            if found.returncode != 0:
                return None
        return target.removeprefix("refs/heads/")
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if i + 1 < len(args):
                target = args[i + 1]
                if target == "-":
                    return "-"
                return target.split("/", 1)[1] if (saw_track and "/" in target) else target.removeprefix("refs/heads/")
            return None
        if arg in create_flags:
            if i + 1 < len(args):
                target = args[i + 1]
                return "-" if target == "-" else target.removeprefix("refs/heads/")
            return "-"
        if arg.startswith(("--create=", "--force-create=", "--orphan=")):
            target = arg.split("=", 1)[1]
            return "-" if target == "-" else target.removeprefix("refs/heads/")
        if arg in value_flags:
            i += 2
            continue
        if arg == "-":
            return "-"
        if arg.startswith("-"):
            i += 1
            continue
        if saw_track and "/" in arg:
            return arg.split("/", 1)[1]
        return arg.removeprefix("refs/heads/")
    return None


def _update_tracked_branch(simple: Simple, tracked_branch: str | None) -> str | None:
    for idx in candidates(simple.words):
        words = simple.words[idx:]
        if not words:
            continue
        if _cwd_changed(words):
            tracked_branch = ""
        elif (switched := _switched_branch(words)) is not None:
            tracked_branch = switched
    return tracked_branch


def check_bash(command: str, depth: int = 0) -> str | None:
    if depth > MAX_DEPTH:
        return "nested shells are too deep to check; run the command directly"
    try:
        commands = ShellParser(command).parse()
    except (ValueError, RecursionError):
        return "command syntax could not be safely parsed; simplify the command"
    allowed_t3_cats = _t3_secret_cat_for_consumer(commands)
    tracked_branch: str | None = None
    for simple in commands:
        if reason := check_simple(
            simple, depth,
            allow_t3_cat=(id(simple) in allowed_t3_cats),
            tracked_branch=tracked_branch,
        ):
            return reason
        tracked_branch = _update_tracked_branch(simple, tracked_branch)
    return None


def check_simple(simple: Simple, depth: int, allow_t3_cat: bool = False,
                 tracked_branch: str | None = None) -> str | None:
    starts = candidates(simple.words)
    prog = _first_real_program(simple.words)
    for op, value in simple.reads:
        if op == "<" and is_t3_secret_file(value) and prog and prog not in SECRET_DISPLAY_PROGRAMS:
            continue
        if secret_kind(value):
            return SECRET_REASON
    for target in simple.writes:
        if secret_kind(target) == "credential":
            return SECRET_REASON
    skip_until = -1
    for index, start in enumerate(starts):
        if start < skip_until:
            continue
        words = simple.words[start:]
        if not index and simple.words and simple.words[0] in {"for", "case", "select"} and len(words) >= 2 and words[1] == "in":
            return None
        # Skip `find` predicates before `-exec` so paths like `.` are not misread as the `.` builtin.
        if index and os.path.basename(words[0]).lower() == "find":
            exec_pos = next((i for i, w in enumerate(words[1:], 1) if w in FIND_EXEC), None)
            skip_until = start + exec_pos + 1 if exec_pos is not None else len(simple.words)
        if index and re.search(r"\s", words[0]):
            reason = check_bash(" ".join(words), depth + 1)
        else:
            reason = check_segment(
                words, depth, simple.stdin,
                allow_t3_cat=(allow_t3_cat and not index),
                tracked_branch=tracked_branch,
                from_wrapper=(index > 0),
            )
        if reason:
            return reason
    return None


def shell_code(words: list[str], stdin: list[list[str]], depth: int) -> str | None:
    code: list[str] = []
    for index, word in enumerate(words[1:], 1):
        if word.startswith("--command="):
            return check_bash(word.split("=", 1)[1], depth + 1)
        if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", word) or word == "--command":
            code = [w for w in words[index + 1:] if not w.startswith("-")]
            break
    texts = code if code else [item for holder in stdin for item in holder]
    for text in texts:
        if reason := check_bash(text, depth + 1):
            return reason
    return None


def _find_roots(args: list[str]) -> list[str]:
    """Extract search root paths from `find`, skipping leading symlink/optimization flags (-L/-H/-P/-O*)."""
    roots: list[str] = []
    for arg in args:
        if not roots and (arg in {"-L", "-H", "-P"} or arg.startswith("-O")):
            continue
        if arg.startswith("-") or arg in ("(", "!"):
            break
        roots.append(arg)
    return roots


def check_segment(words: list[str], depth: int, stdin: list[list[str]] = (),
                  allow_t3_cat: bool = False, tracked_branch: str | None = None,
                  from_wrapper: bool = False) -> str | None:
    if not words:
        return None
    program = os.path.basename(words[0])
    lower = program.lower()
    if lower in PUSH_ALIASES:
        return ALIAS_REASON
    if lower in ("git-push", "git-send-pack", "git-http-push"):
        return PLAIN_PUSH
    if lower == "mkfs" or lower.startswith("mkfs.") or lower in {"mke2fs", "wipefs"}:
        return "formatting disks or filesystems is done by the user"
    if lower == "dd":
        for arg in words[1:]:
            if arg.startswith("of="):
                target = normalize_guard_path(arg[3:])
                if (
                    target.startswith("/dev/")
                    and target not in {"/dev/null", "/dev/zero", "/dev/stdout", "/dev/stderr", "/dev/full"}
                    and not target.startswith("/dev/fd/")
                ):
                    return "writing raw data to block devices with dd is done by the user"
    if lower in SHELLS:
        return shell_code(words, list(stdin), depth)
    if lower == "eval":
        return check_bash(" ".join(words[1:]), depth + 1)
    if lower == "git":
        if reason := git_command(words, tracked_branch=tracked_branch):
            return reason
    if lower == "gh":
        if reason := gh_command(words[1:]):
            return reason
    if lower == "stow" and any(ch in arg for arg in words[1:] for ch in "*?["):
        return "never run Stow over a glob of packages; name each package"
    if lower == "rm" and any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", a) or a == "--recursive" for a in words[1:]):
        if any(not a.startswith("-") and is_destructive_path(a) for a in words[1:]):
            return "recursive deletion of /, .., HOME, ~/.dotfiles or top-level HOME folders is blocked"
    if lower == "find":
        roots = _find_roots(words[1:])
        if "-delete" in words[1:] and any(is_destructive_path(root, allow_top_home=True) for root in roots):
            return "find -delete on /, .., HOME or ~/.dotfiles is blocked"
        exec_idx = next((i for i, w in enumerate(words[1:], 1) if w in FIND_EXEC), None)
        if exec_idx is not None and exec_idx + 1 < len(words):
            exec_prog = os.path.basename(words[exec_idx + 1]).lower()
            if exec_prog not in NAMES_ONLY:
                if any(secret_kind(root) for root in roots):
                    return SECRET_REASON
                for i in range(1, exec_idx):
                    if words[i] in {"-name", "-iname", "-path", "-ipath"} and i + 1 < exec_idx:
                        if words[i - 1] in {"!", "-not"}:
                            continue
                        if secret_kind(words[i + 1]):
                            return SECRET_REASON
        return None
    head = words[1:words.index("--")] if "--" in words else words[1:]
    if lower == "op" and (OP_READS & set(head) or "--no-masking" in head):
        return "read secrets only through with-secrets for the process that needs them"
    if allow_t3_cat and lower == "cat" and len(words) == 2 and is_t3_secret_file(words[1]):
        return None
    if from_wrapper and lower not in SECRET_WRAPPER_CHECK_PROGRAMS:
        return None
    return secret_use(lower, words)


def git_parts(words: list[str]) -> tuple[list[str], str, list[str]]:
    index = 1
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in GIT_VALUE_FLAGS else 1
    return words[1:index], (words[index] if index < len(words) else ""), words[index + 1:]


def current_branch(repo: list[str]) -> str:
    try:
        res = subprocess.run(
            ["git", *repo, "branch", "--show-current"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip() if res.returncode == 0 else ""


def is_tag(ref: str, repo: list[str]) -> bool:
    for name in filter(None, ref.split(":")):
        if name.startswith("refs/tags/") or TAG_NAME.fullmatch(name.removeprefix("refs/heads/")):
            return True
        if not re.fullmatch(BRANCH, name):
            continue
        try:
            found = subprocess.run(
                ["git", *repo, "show-ref", "--verify", "--quiet", f"refs/tags/{name}"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=3,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if found.returncode == 0:
            return True
    return False


def _target_branch(refspec: str, repo: list[str], *, tracked_branch: str | None = None) -> str:
    target = refspec.split(":", 1)[1] if ":" in refspec else refspec
    if target == "HEAD":
        return tracked_branch if tracked_branch is not None else current_branch(repo)
    return target.removeprefix("refs/heads/")


def _git_config_key(option: str, value: str) -> tuple[str | None, int]:
    if option in ("-c", "--config-env"):
        return value.split("=", 1)[0].lower(), 2
    if option.startswith("--config-env="):
        return option.split("=", 1)[1].split("=", 1)[0].lower(), 1
    if option.startswith("-c") and len(option) > 2:
        return option[2:].lstrip("=").split("=", 1)[0].lower(), 1
    return None, 2 if option in GIT_VALUE_FLAGS else 1


def git_command(words: list[str], *, tracked_branch: str | None = None) -> str | None:
    options, sub, args = git_parts(words)
    index, repo = 0, []
    while index < len(options):
        option, value = options[index], options[index + 1] if index + 1 < len(options) else ""
        cfg_key, step = _git_config_key(option, value)
        if cfg_key is not None:
            if cfg_key.startswith("alias."):
                return "inline git aliases are never allowed; write the git command itself"
            if cfg_key == "core.hookspath":
                return "changing core.hooksPath is done by the user"
        if option == "-C":
            repo += ["-C", value]
        index += step
    if sub == "config":
        for key, value in zip(args, args[1:]):
            if key.lower().startswith("alias.") and (value.startswith("!") or re.search(r"\bpush\b", value)):
                return "git aliases that push or run shell commands are defined by the user"
            if PUSH_CONFIG.fullmatch(key):
                return "git settings that change what a push sends are set by the user"
        config_value_flags = {"-f", "--file", "--blob", "--type", "--default"}
        flags, positionals, after_sep, skip = set(), [], False, False
        for arg in args:
            if skip:
                skip = False
                continue
            if not after_sep and arg == "--":
                after_sep = True
            elif not after_sep and arg in config_value_flags:
                flags.add(arg)
                skip = True
            elif not after_sep and arg.startswith("-"):
                flags.add(arg.split("=", 1)[0])
            else:
                positionals.append(arg)
        mutating_flags = {"--unset", "--unset-all", "--replace-all", "--add", "--rename-section", "--remove-section"}
        read_flags = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "--show-origin", "--show-scope"}
        if positionals:
            head = positionals[0].lower()
            if head == "core" and "--remove-section" in flags:
                return "changing core.hooksPath is done by the user"
            if head == "remove-section" and len(positionals) >= 2 and positionals[1].lower() == "core":
                return "changing core.hooksPath is done by the user"
            if head == "core.hookspath" and (
                (mutating_flags & flags) or (len(positionals) >= 2 and not (read_flags & flags))
            ):
                return "changing core.hooksPath is done by the user"
            if head == "set" and len(positionals) >= 3 and positionals[1].lower() == "core.hookspath":
                return "changing core.hooksPath is done by the user"
            if head == "unset" and len(positionals) >= 2 and positionals[1].lower() == "core.hookspath":
                return "changing core.hooksPath is done by the user"
    if sub == "remote" and (any(arg.startswith("--mirror") for arg in args) or {"set-url", "--push"} <= set(args)):
        return "git settings that change what a push sends are set by the user"
    if sub == "credential" and {"fill", "get"} & set(args):
        return SECRET_REASON
    if sub in ("send-pack", "http-push") or (sub in ("subtree", "lfs") and "push" in args):
        return PLAIN_PUSH
    if sub != "push":
        return None
    return git_push(args, repo, tracked_branch=tracked_branch)


def git_push(args: list[str], repo: list[str], *, tracked_branch: str | None = None) -> str | None:
    positional, skip = [], False
    for arg in args:
        if skip:
            skip = False
            continue
        name = arg.split("=", 1)[0]
        if name in PUSH_BLOCK_FLAGS or re.fullmatch(r"-[a-zA-Z]*[fd][a-zA-Z]*", arg):
            return PLAIN_PUSH
        if arg.startswith("-"):
            skip = arg in PUSH_VALUE_FLAGS
        else:
            positional.append(arg)
    refspecs = positional[1:]
    if len(refspecs) > 1:
        return "publish one verified ref per push"
    if any(ref.startswith(("+", ":")) for ref in refspecs):
        return "forced or deleting refspecs are never allowed"
    if any("*" in ref for ref in refspecs):
        return "wildcard refspecs are never allowed"
    if any(is_tag(ref, repo) for ref in refspecs):
        return "git push of a tag is never allowed"
    implicit_head = not refspecs or (
        (refspecs[0].split(":", 1)[1] if ":" in refspecs[0] else refspecs[0]) == "HEAD"
    )
    if implicit_head and tracked_branch == "-":
        return "implicit push after ambiguous branch switch; name the branch explicitly"
    if refspecs:
        branch = _target_branch(refspecs[0], repo, tracked_branch=tracked_branch)
    else:
        branch = tracked_branch if tracked_branch is not None else current_branch(repo)
    if branch in INTEGRATION_BRANCHES:
        return INTEGRATION_PUSH
    return None


def _strip_gh_repo_flag(args: list[str]) -> list[str]:
    cleaned: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg in {"-R", "--repo"}:
            skip = True
            continue
        if arg.startswith(("-R=", "--repo=")) or (arg.startswith("-R") and len(arg) > 2):
            continue
        cleaned.append(arg)
    return cleaned


def gh_command(args: list[str]) -> str | None:
    args = _strip_gh_repo_flag(args)
    if args[:2] == ["repo", "delete"]:
        return "deleting repositories is done by the user"
    if args[:2] == ["repo", "edit"]:
        for index, arg in enumerate(args):
            if arg == "--visibility=public":
                return "making a repository public is done by the user"
            if arg == "--visibility" and index + 1 < len(args) and args[index + 1] == "public":
                return "making a repository public is done by the user"
    if args[:2] == ["pr", "merge"]:
        return MERGE_REASON
    if args[:2] == ["auth", "token"] or (args[:2] == ["auth", "status"] and {"-t", "--show-token"} & set(args)):
        return SECRET_REASON
    if args[:1] == ["api"]:
        method = ""
        endpoint = ""
        skip = False
        for index, arg in enumerate(args[1:], 1):
            if skip:
                skip = False
                continue
            if arg in ("-X", "--method") and index + 1 < len(args):
                method = args[index + 1]
                skip = True
            elif arg.startswith(("--method=", "-X")) and arg not in ("-X", "--method"):
                method = arg.removeprefix("--method=").removeprefix("-X").lstrip("=")
            elif arg in ("-f", "-F", "--field", "--raw-field", "--input", "-H", "--header", "-q", "--jq", "-t", "--template"):
                skip = True
            elif not arg.startswith("-") and not endpoint:
                endpoint = arg
        upper = method.upper()
        writes = upper not in ("", "GET") or any(re.match(r"-[fF]|--(raw-)?field|--input", a) for a in args)
        merges_pr = writes and bool(
            re.fullmatch(r"(?:https://api\.github\.com)?/?repos/[^/]+/[^/]+/pulls/[^/]+/merge/?", endpoint)
        )
        gql_merge = writes and bool(re.search(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b", " ".join(args)))
        if merges_pr or gql_merge:
            return MERGE_REASON
        refs = bool(re.search(r"(^|/)git/(refs|tags)\b|\b(deleteRef|updateRefs?|createRef)\b", " ".join(args)))
        deletes_repo = upper == "DELETE" and bool(re.fullmatch(r"/?repos/[^/]+/[^/]+/?", endpoint))
        if deletes_repo or (writes and refs):
            return "deleting repositories or rewriting refs through the GitHub API is done by the user"
    return None


def _check_secret_path(arg: str, *, allow_dotenv_write: bool = False) -> str | None:
    kind = secret_kind(arg)
    if not kind:
        return None
    if allow_dotenv_write and kind == "dotenv":
        return None
    return SECRET_REASON


def secret_use(program: str, words: list[str]) -> str | None:
    """Block positional secret paths across programs by default; exempt metadata-only tools and safe flags."""
    if program in NAMES_ONLY or program in WRAPPERS or program in {"cd", "pushd", "popd", "export", "unset", "true", "false"}:
        return None
    args = words[1:]
    if program == "git":
        _, sub, git_args = git_parts(words)
        if sub in {"check-ignore", "status", "branch", "tag", "notes", "commit", "add", "reset", "checkout", "switch", "stash"}:
            return None
        if sub == "rm" and "--cached" in git_args:
            return None
        reads_file = (
            sub in {"show", "blame", "grep", "cat-file", "diff"}
            or (sub == "log" and any(a in {"-p", "-u", "--patch", "--patch-with-stat"} for a in git_args))
        )
        if reads_file:
            for arg in git_args:
                if arg.startswith("-"):
                    continue
                if secret_kind(arg):
                    return SECRET_REASON
                if ":" in arg and not re.match(r"^[A-Za-z]:[\\/]", arg):
                    if secret_kind(arg.rsplit(":", 1)[1]):
                        return SECRET_REASON
        return None
    if program == "gh":
        # Non-secret metadata/PR/issue commands; `gh_command` handles auth/destructive rules.
        return None
    if program in WRITERS:
        return SECRET_REASON if any(secret_kind(a) == "credential" for a in args) else None

    is_search = program in {"grep", "egrep", "fgrep", "rg"}
    is_script_filter = program in {"sed", "awk", "jq", "yq"}
    secret_value_flags = PROGRAM_SECRET_VALUE_FLAGS.get(program, set())
    skip_value_flags = PROGRAM_SKIP_VALUE_FLAGS.get(program, set())
    skip_two_value_flags = PROGRAM_SKIP_TWO_VALUE_FLAGS.get(program, set())
    skip_count = 0
    check_next_flag: str | None = None
    saw_script_flag = False
    positionals: list[str] = []
    for arg in args:
        if skip_count > 0:
            skip_count -= 1
            continue
        if check_next_flag is not None:
            flag = check_next_flag
            check_next_flag = None
            if flag in NEGATABLE_GLOB_FLAGS and arg.startswith("!"):
                continue
            target = arg.split("@", 1)[1] if program in {"curl", "wget"} and "@" in arg else arg
            if _check_secret_path(target):
                return SECRET_REASON
            continue
        if arg.startswith(SKIP_OPTION_PREFIXES):
            continue
        if arg in SKIP_OPTION_VALUE_FLAGS or arg in skip_value_flags:
            skip_count = 1
            continue
        if arg in skip_two_value_flags:
            skip_count = 2
            continue
        if arg in MESSAGE_VALUE_FLAGS or (is_script_filter and arg in {"-e", "--expression"}):
            saw_script_flag = True
            skip_count = 1
            continue
        if is_search and arg in {"-e", "--regexp"}:
            saw_script_flag = True
            skip_count = 1
            continue
        if arg.startswith(("--regexp=", "--expression=")):
            saw_script_flag = True
            continue
        if arg in secret_value_flags:
            if (is_search or is_script_filter) and arg in SCRIPT_FILE_FLAGS:
                saw_script_flag = True
            check_next_flag = arg
            continue
        if arg.startswith("-"):
            if arg.startswith("--") and "=" in arg:
                opt, val = arg.split("=", 1)
                if opt in secret_value_flags:
                    if (is_search or is_script_filter) and opt in SCRIPT_FILE_FLAGS:
                        saw_script_flag = True
                    if opt in NEGATABLE_GLOB_FLAGS and val.startswith("!"):
                        continue
                    target = val.split("@", 1)[1] if program in {"curl", "wget"} and "@" in val else val
                    if target and _check_secret_path(target):
                        return SECRET_REASON
                elif program in {"curl", "wget"} and "@" in val:
                    if _check_secret_path(val.split("@", 1)[1]):
                        return SECRET_REASON
            elif not arg.startswith("--") and len(arg) > 2 and arg[:2] in secret_value_flags:
                opt, val = arg[:2], arg[2:]
                if (is_search or is_script_filter) and opt in SCRIPT_FILE_FLAGS:
                    saw_script_flag = True
                if opt in NEGATABLE_GLOB_FLAGS and val.startswith("!"):
                    continue
                target = val.split("@", 1)[1] if program in {"curl", "wget"} and "@" in val else val
                if target and _check_secret_path(target):
                    return SECRET_REASON
            continue
        if program == "dd" and arg.startswith("if="):
            if _check_secret_path(arg[3:]):
                return SECRET_REASON
            continue
        if program in {"curl", "wget"} and "@" in arg:
            target = arg.split("@", 1)[1]
            if _check_secret_path(target):
                return SECRET_REASON
            continue
        positionals.append(arg)

    if is_search or is_script_filter:
        if not saw_script_flag and positionals:
            positionals = positionals[1:]
    if program in {"cp", "mv", "install"} and len(positionals) >= 2 and not any(
        re.fullmatch(r"-t.*|--target-directory(=.*)?", a) for a in args
    ):
        if _check_secret_path(positionals[-1], allow_dotenv_write=True):
            return SECRET_REASON
        positionals = positionals[:-1]
    recursive_dir_read = (
        program == "rg"
        or (is_search and any(re.fullmatch(r"-[^-]*[rR][^-]*|--recursive|--dereference-recursive", a) for a in args))
        or (program in {"cp", "rsync"} and any(re.fullmatch(r"-[^-]*[rRa][^-]*|--recursive|--archive", a) for a in args))
    )
    for path in positionals:
        if _check_secret_path(path):
            return SECRET_REASON
        if recursive_dir_read and any(
            SENSITIVE_GREP_ROOT_RE.search(resolve_real_path(candidate))
            for candidate in expand_braces(path)
        ):
            return SECRET_REASON
    return None


# --- PowerShell parser ---------------------------------------------------------------------------

PS_TOKEN = re.compile(r"""'(?:[^']|'')*'|"(?:[^"`]|`.)*"|\$\{[^}]*\}\S*|\|\||&&|[;|(){}\n]|[^\s;|(){}]+""")
PS_SEPARATORS = {";", "|", "||", "&&", "(", ")", "{", "}", "\n"}
PS_PROGRAMS = {
    "rm": {"remove-item", "ri", "rm", "del", "erase", "rd", "rmdir"},
    "cat": {"get-content", "gc", "cat", "type"},
    "cp": {"copy-item", "cpi", "cp", "copy"},
    "mv": {"move-item", "mi", "mv", "move"},
}
PS_HOME = re.compile(
    r"^(\$env:(userprofile|home)|\$\{env:(userprofile|home)\}|\$home|\$\{home\}"
    r"|%userprofile%|%homedrive%%homepath%|~)(?=$|[\\/])",
    re.I,
)


def ps_word(token: str) -> str:
    if len(token) > 1 and token[0] == token[-1] == "'":
        token = token[1:-1].replace("''", "'")
    elif len(token) > 1 and token[0] == token[-1] == '"':
        token = re.sub(r"`(.)", r"\1", token[1:-1])
    return PS_HOME.sub("~", token.replace("\\", "/"))


def check_powershell(command: str, depth: int = 0) -> str | None:
    if depth > MAX_DEPTH:
        return "nested shells are too deep to check; run the command directly"
    segments: list[list[str]] = []
    current: list[str] = []
    skip_redir = False
    comment = False
    for match in PS_TOKEN.finditer(command):
        token = match.group()
        if comment:
            if token == "\n":
                comment = False
            continue
        if token.startswith("#"):
            comment = True
            continue
        if skip_redir:
            skip_redir = False
            continue
        if re.fullmatch(r"[0-9*&]?>>?(&[0-9])?", token):
            skip_redir = not token.endswith(("&1", "&2"))
            continue
        if re.fullmatch(r"[0-9*&]?>>?\S+", token):
            continue
        if token in PS_SEPARATORS:
            if current:
                segments.append(current)
            current = []
        else:
            current.append(ps_word(token))
    if current:
        segments.append(current)
    recursive = re.compile(r"-r(e(c(u(r(s(e)?)?)?)?)?)?(:\$true)?|/s", re.I)
    tracked_branch: str | None = None
    for words in segments:
        while words and (words[0] in {"&", "."} or words[0].lower() in {"do", "then", "else", "elif"}):
            words = words[1:]
        if not words:
            continue
        name = os.path.basename(words[0]).lower().removesuffix(".exe")
        if name in {"gp", "gpv"}:
            continue
        # Bash commands run through both parsers on Windows; skip POSIX loop/case headers.
        if name in {"for", "case", "select"} and len(words) >= 3 and words[2] == "in":
            continue
        if name in {"powershell", "pwsh"}:
            flags = [i for i, w in enumerate(words) if w.lower() in {"-command", "-c"}]
            if flags and flags[0] + 1 < len(words):
                if reason := check_powershell(" ".join(words[flags[0] + 1:]), depth + 1):
                    return reason
            continue
        if name in {"iex", "invoke-expression"}:
            if reason := check_powershell(" ".join(words[1:]), depth + 1):
                return reason
            continue
        if name == "cmd":
            flags = [i for i, w in enumerate(words) if w.lower() in {"/c", "/k"}]
            if flags and (reason := check_powershell(" ".join(words[flags[0] + 1:]), depth + 1)):
                return reason
            continue
        program = next((posix for posix, names in PS_PROGRAMS.items() if name in names), name)
        args = ["-r" if program == "rm" and recursive.fullmatch(w) else w for w in words[1:]]
        if reason := check_segment([program, *args], depth, tracked_branch=tracked_branch):
            return reason
        if _cwd_changed(words):
            tracked_branch = ""
        elif (switched := _switched_branch([program, *args])) is not None:
            tracked_branch = switched
    return None


# --- Tool routing --------------------------------------------------------------------------------

def patch_paths(data) -> list[str]:
    texts = []
    if isinstance(data, str):
        texts.append(data)
    elif isinstance(data, dict):
        texts.extend(v for v in data.values() if isinstance(v, str))
    return [
        path
        for text in texts
        for path in re.findall(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", text, re.M)
    ]


def is_antigravity(event: dict) -> bool:
    return "hookEventName" in event or "toolCall" in event


def _is_blocked_mcp_merge(tool: str, data: dict) -> bool:
    if tool in {"mcp__t3-code__pull_request_merge", "mcp_t3-code_pull_request_merge"}:
        return True
    if tool in {"mcp__t3-code__tool_call", "call_mcp_tool"}:
        name = data.get("name") or data.get("ToolName")
        return name == "pull_request_merge"
    return False


def check_grep(data: dict) -> str | None:
    raw_path = data.get("path")
    raw_glob = data.get("glob")
    base = resolve_real_path(raw_path) if isinstance(raw_path, str) and raw_path else normalize_guard_path(os.getcwd())
    if secret_kind(base) in ("credential", "dotenv") or SENSITIVE_GREP_ROOT_RE.search(base):
        return SECRET_REASON
    if isinstance(raw_glob, str) and raw_glob:
        for variant in re.split(r"[\s,]+", raw_glob.replace("\\", "/")):
            if not variant or variant.startswith("!"):
                continue
            if _check_secret_path(resolve_real_path(variant, base)) or _check_secret_path(variant):
                return SECRET_REASON
    return None


def decide_antigravity(event: dict) -> str | None:
    tool_call = event.get("toolCall")
    if not isinstance(tool_call, dict):
        return None
    tool = str(tool_call.get("name") or "")
    data = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    if _is_blocked_mcp_merge(tool, data):
        return MERGE_REASON
    if tool == "run_command" and isinstance(data.get("CommandLine"), str):
        command = data["CommandLine"]
        return check_powershell(command) if os.name == "nt" else check_bash(command)
    read_tools = {"read_file", "view_file"}
    write_tools = {"write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
    if tool in read_tools | write_tools:
        path = next((v for k in ("Path", "AbsolutePath", "TargetFile") if isinstance((v := data.get(k)), str)), None)
        if path is not None:
            resolved = resolve_real_path(path)
            kind = secret_kind(resolved)
            if kind == "credential" or (tool in read_tools and kind == "dotenv"):
                return SECRET_REASON
    return None


def decide(event: dict) -> str | None:
    if is_antigravity(event):
        return decide_antigravity(event)
    tool = str(event.get("tool_name") or "")
    data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if _is_blocked_mcp_merge(tool, data):
        return MERGE_REASON
    if tool == "Read" and isinstance(data.get("file_path"), str):
        if secret_kind(resolve_real_path(data["file_path"])) in ("credential", "dotenv"):
            return SECRET_REASON
    if tool == "Grep":
        return check_grep(data)
    if tool in {"Write", "Edit", "MultiEdit"} and isinstance(data.get("file_path"), str):
        if secret_kind(resolve_real_path(data["file_path"])) == "credential":
            return SECRET_REASON
    if tool == "apply_patch":
        if any(secret_kind(resolve_real_path(p)) == "credential" for p in patch_paths(data)):
            return SECRET_REASON
    if tool in {"Bash", "Monitor"} and isinstance(data.get("command"), str):
        cmd = data["command"]
        return check_bash(cmd) or (check_powershell(cmd) if os.name == "nt" else None)
    if tool == "PowerShell" and isinstance(data.get("command"), str):
        return check_powershell(data["command"])
    return None


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(event, dict):
        return 0
    cwd = event.get("cwd")
    if not (isinstance(cwd, str) and cwd) and isinstance(event.get("workspacePaths"), list) and event["workspacePaths"]:
        cwd = event["workspacePaths"][0]
    if isinstance(cwd, str) and os.path.isdir(cwd):
        os.chdir(cwd)
    try:
        reason = decide(event)
    except Exception:
        reason = "the guard failed on this input and blocks it; simplify the command"
    if is_antigravity(event):
        result = {"decision": "deny", "reason": f"Blocked by ai-guard: {reason}."} if reason else {"decision": "allow"}
        print(json.dumps(result))
        return 0
    if reason:
        print(f"Blocked by ai-guard: {reason}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
