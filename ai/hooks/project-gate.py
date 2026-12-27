#!/usr/bin/env python3
"""Per-project deterministic verification gate for Claude Code and Antigravity hooks.

Opt-in per repository through local Git config (never ~/.gitconfig or includes):

    git config --local ai.format "pnpm exec prettier --write --ignore-unknown"
    git config --local ai.check  "pnpm lint && pnpm typecheck"

- `format` (PostToolUse on Write|Edit|MultiEdit or write_file|edit_file): runs
  `ai.format` with the edited file appended. Never blocks.
- `check` (Stop): runs `ai.check` when HEAD, command, or working tree changed
  since the last passing run. Exits 2 (or protojson `continue`) once per cycle.
- `commit` (PreToolUse on Bash|PowerShell or run_command): detects `git commit`
  and runs `ai.check` only if configured in that repo and the fingerprint changed.
- `session-start`: advertises active `ai.check` / `ai.format` settings once.
- `suggest`: prints candidate commands from package.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

BUDGET = {"check": 290, "format": 27, "commit": 290, "session-start": 4}
GIT_TIMEOUT = 20
KILL_TIME = 8
TAIL = 40
REPORTED = -1
deadline = time.monotonic() + BUDGET["check"]

QUOTED = r"""(?:"[^"]*"|'[^']*'|[^\s"';&|])+"""
COMMIT = re.compile(
    r"(?:^|[;&|(\n])\s*(?:&\s*)?(?:\w+=" + QUOTED + r"\s+)*"
    r"""(?:"[^"\n]*[\\/])?(?:[^\s"';&|]*[\\/])?git(?:\.exe)?"?"""
    r"(?:\s+-C\s+(?P<path>" + QUOTED + r")|\s+-c\s+" + QUOTED + r"|\s+-[pP]"
    r"|\s+--(?:git-dir|work-tree|namespace)(?:=|\s+)" + QUOTED + r"|\s+--[\w-]+(?:=" + QUOTED + r")?)*"
    r"\s+commit(?![\w-])"
)


def remaining() -> float:
    return deadline - time.monotonic()


def git(root: Path, *args: str, raw: bool = False):
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        timeout=max(1, min(GIT_TIMEOUT, remaining())),
    )
    if raw:
        return result.stdout
    return result.stdout.decode("utf-8", "replace").strip() if result.returncode == 0 else ""


def repo(cwd: str) -> Path | None:
    top = git(Path(cwd or "."), "rev-parse", "--show-toplevel")
    return Path(top) if top else None


def setting(root: Path | None, key: str) -> str:
    return git(root, "config", "--local", "--get", key) if root else ""


def fingerprint(root: Path, command: str, status: bytes) -> str:
    """Hash HEAD, command text, status, diff, and untracked file contents."""
    digest = hashlib.sha256()
    for part in (
        git(root, "rev-parse", "--verify", "-q", "HEAD").encode(),
        command.encode(),
        status,
        git(root, "diff", "HEAD", "--binary", raw=True),
    ):
        digest.update(hashlib.sha256(part).digest())
    for entry in status.split(b"\0"):
        if entry.startswith(b"?? "):
            path = root / entry[3:].decode("utf-8", "replace")
            if path.is_file():
                digest.update(path.read_bytes())
    return digest.hexdigest()


def kill_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                capture_output=True,
                timeout=KILL_TIME / 2,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.kill()


def run(command: str, root: Path, timeout: float) -> tuple[int, str]:
    timeout -= KILL_TIME
    if timeout < 1:
        return 124, "no time left in the hook budget"
    group = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    process = subprocess.Popen(
        command, shell=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **group
    )
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process)
        try:
            process.communicate(timeout=KILL_TIME / 4)
        except subprocess.TimeoutExpired:
            pass
        finally:
            try:
                process.stdout.close()
                process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return 124, f"timed out after {int(timeout)} s"
    return process.returncode, output.decode("utf-8", "replace")


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def is_antigravity(event: dict) -> bool:
    return "hookEventName" in event or "toolCall" in event or "conversationId" in event


def event_cwd(event: dict) -> str:
    cwd = event.get("cwd")
    if isinstance(cwd, str) and cwd:
        return cwd
    paths = event.get("workspacePaths")
    if isinstance(paths, list) and paths and isinstance(paths[0], str):
        return paths[0]
    return ""


def format_file(event: dict) -> int:
    root = repo(event_cwd(event))
    path = (event.get("tool_input") or {}).get("file_path")
    if not path and isinstance(event.get("toolCall"), dict):
        args = event["toolCall"].get("args")
        path = args.get("Path") if isinstance(args, dict) else None
    command = setting(root, "ai.format")
    if command and path:
        file = Path(path) if Path(path).is_absolute() else root / path
        if file.is_file() and file.resolve().is_relative_to(root.resolve()):
            quoted = f'"{file}"' if sys.platform == "win32" else shlex.quote(str(file))
            run(f"{command} {quoted}", root, remaining() - 1)
    if is_antigravity(event):
        print("{}")
    return 0


def check_result(event: dict) -> tuple[int, str]:
    root = repo(event_cwd(event))
    command = setting(root, "ai.check")
    if not command:
        return 0, ""
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    if not git_dir:
        return 0, ""
    passed, failed = Path(git_dir) / "ai-gate-pass", Path(git_dir) / "ai-gate-fail"
    status = git(root, "status", "--porcelain=v1", "-uall", "-z", raw=True)
    state = fingerprint(root, command, status)
    if state == read(passed):
        return 0, ""
    if not status and not (read(passed) or read(failed)):
        # Record clean baseline on first visit without running checks on old state.
        passed.write_text(state, encoding="utf-8")
        return 0, ""
    again = bool(event.get("stop_hook_active") or event.get("continuationActive"))
    if not (again and state == read(failed)):
        code, output = run(command, root, remaining() - 2)
        if code == 0:
            passed.write_text(state, encoding="utf-8")
            failed.unlink(missing_ok=True)
            return 0, ""
        failed.write_text(state, encoding="utf-8")
    if again:
        return REPORTED, f"project-gate: `{command}` still fails; report it to the user."
    tail = "\n".join(output.strip().splitlines()[-TAIL:])
    return 2, (
        f"project-gate: `{command}` failed (exit {code}). Fix the cause, do not skip "
        f"or weaken checks, then finish.\n{tail}"
    )


def check(event: dict) -> int:
    code, message = check_result(event)
    if message:
        print(message, file=sys.stderr)
    return code


def stop(event: dict) -> int:
    if is_antigravity(event):
        reason = event.get("terminationReason")
        if isinstance(reason, str) and reason and reason != "NO_TOOL_CALL":
            print(json.dumps({"decision": "stop"}))
            return 0
        code, message = check_result(event)
        if code == 2:
            print(json.dumps({"decision": "continue", "reason": message}))
            return 0
        if code == REPORTED and message:
            print(message, file=sys.stderr)
        print(json.dumps({"decision": "stop"}))
        return 0
    code = check(event)
    return 0 if code == REPORTED else code


def session_start(event: dict) -> int:
    cwd = event_cwd(event)
    root = repo(cwd) if cwd else None
    parts = []
    if root:
        if check_cmd := setting(root, "ai.check"):
            parts.append(f"ai.check={check_cmd}")
        if format_cmd := setting(root, "ai.format"):
            parts.append(f"ai.format={format_cmd}")
    antigravity = is_antigravity(event)
    if parts:
        message = "Workspace project-gate active: " + "; ".join(parts) + "."
        if antigravity:
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": message}}]}))
        else:
            print(message)
    elif antigravity:
        print("{}")
    return 0


def pre_commit(event: dict) -> int:
    antigravity = is_antigravity(event)
    if antigravity:
        tool_call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
        args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
        command = args.get("CommandLine") if tool_call.get("name") == "run_command" else None
    else:
        command = (
            (event.get("tool_input") or {}).get("command")
            if event.get("tool_name") in ("Bash", "PowerShell")
            else None
        )
    if not isinstance(command, str):
        if antigravity:
            print(json.dumps({"decision": "allow"}))
        return 0
    match = COMMIT.search(command)
    if not match:
        if antigravity:
            print(json.dumps({"decision": "allow"}))
        return 0
    if match.group("path"):
        target = Path(event_cwd(event) or ".") / match.group("path").strip("\"'")
        event = {**event, "cwd": str(target)}
    code, message = check_result(event)
    if antigravity:
        print(json.dumps({"decision": "deny", "reason": message} if code == 2 else {"decision": "allow"}))
        return 0
    if code == 2 and message:
        print(message, file=sys.stderr)
        return 2
    return 0


def suggest(cwd: str) -> int:
    root = repo(cwd) or Path(cwd)
    try:
        scripts = json.loads((root / "package.json").read_text(encoding="utf-8")).get("scripts", {})
    except (OSError, ValueError):
        print("No package.json scripts found; set ai.check by hand.")
        return 1
    lock = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lockb": "bun", "bun.lock": "bun"}
    manager = next((tool for name, tool in lock.items() if (root / name).exists()), "npm run")
    fast = [name for name in ("lint", "typecheck", "type-check", "check", "test:unit") if name in scripts]
    print("Scripts:", ", ".join(sorted(scripts)) or "none")
    if fast:
        print("Candidate: git config --local ai.check " + shlex.quote(" && ".join(f"{manager} {s}" for s in fast)))
    if "prettier" in json.dumps(scripts) or any(
        (root / f).exists() for f in (".prettierrc", ".prettierrc.json", "prettier.config.js", "prettier.config.mjs")
    ):
        runner = "npx" if manager == "npm run" else f"{manager} exec"
        print("Candidate: git config --local ai.format " + shlex.quote(f"{runner} prettier --write --ignore-unknown"))
    return 0


def main() -> int:
    global deadline
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "suggest":
        return suggest(sys.argv[2] if len(sys.argv) > 2 else ".")
    deadline = time.monotonic() + BUDGET.get(mode, BUDGET["format"])
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    try:
        return {
            "format": format_file,
            "check": stop,
            "commit": pre_commit,
            "session-start": session_start,
        }.get(mode, lambda _: 0)(event)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"project-gate: {error}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
