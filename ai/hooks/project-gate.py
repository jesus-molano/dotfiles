#!/usr/bin/env python3
"""Per-project verification gate for Claude Code hooks.

Opt-in per repository through local Git config, so nothing is written to the
project tree or its history:

    git config --local ai.format "pnpm exec prettier --write --ignore-unknown"
    git config --local ai.check  "pnpm lint && pnpm typecheck"

Only the repository's own config counts, never ~/.gitconfig or its includes.
`format` (PostToolUse on Write|Edit|MultiEdit) runs `ai.format` with the edited
file appended; it never blocks. `check` (Stop) runs `ai.check` when HEAD, the
working tree or the command changed since the last passing run; a failure exits
2, so Claude keeps working on it instead of ending the turn. `suggest` prints
candidate commands from package.json. Without the config, no project command
runs and nothing is written to the repository.

`check` also reads the session transcript, in every repository: when the
session applied an edit inside the repository (outside `.git/` and
`.claude/COMMIT_DRAFT`) after its last verification skill or passing run of
`ai.check`, it blocks one stop and asks to verify the current delta. It runs no
command and keeps its one-shot marker under `<git-dir>/ai-verify-reminder/`.
`commit` (PreToolUse on Bash|PowerShell) applies the same rule to a `git commit`
command, once per unverified edit, so the commit waits for the verification.
`git config --local ai.remind false` turns both off for one repository.
"""
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Budget for the whole hook, git calls included, below the hook entry timeouts
# (Stop: 300 s, PostToolUse and PreToolUse: 30 s, SessionStart: 5 s).
BUDGET = {"check": 290, "format": 27, "commit": 27, "session-start": 4}
GIT_TIMEOUT = 20
# Kept free inside the budget so a timed-out command can still be killed and reaped.
KILL_TIME = 8
TAIL = 40
# check() result for a failure already reported in this stop cycle: the turn ends (exit 0).
REPORTED = -1
deadline = time.monotonic() + BUDGET["check"]


def remaining() -> float:
    return deadline - time.monotonic()


def git(root: Path, *args: str, raw: bool = False):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                            timeout=max(1, min(GIT_TIMEOUT, remaining())))
    if raw:
        return result.stdout
    return result.stdout.decode("utf-8", "replace").strip() if result.returncode == 0 else ""


def repo(cwd: str) -> Path | None:
    top = git(Path(cwd or "."), "rev-parse", "--show-toplevel")
    return Path(top) if top else None


def setting(root: Path | None, key: str) -> str:
    # --local: a global or included config must not run commands in every repository.
    return git(root, "config", "--local", "--get", key) if root else ""


def fingerprint(root: Path, command: str, status: bytes) -> str:
    """HEAD, the command and the working tree: after a commit or a stash the state is new."""
    digest = hashlib.sha256()
    for part in (git(root, "rev-parse", "--verify", "-q", "HEAD").encode(), command.encode(),
                 status, git(root, "diff", "HEAD", "--binary", raw=True)):
        digest.update(hashlib.sha256(part).digest())
    # Untracked files have no diff; hash their content too.
    for entry in status.split(b"\0"):
        if entry.startswith(b"?? "):
            path = root / entry[3:].decode("utf-8", "replace")
            if path.is_file():
                digest.update(path.read_bytes())
    return digest.hexdigest()


def kill_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                           timeout=KILL_TIME / 2)
        except (OSError, subprocess.SubprocessError):
            pass  # process.kill() below still stops the shell itself
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)  # the shell leads its own process group
        except ProcessLookupError:
            pass
    process.kill()


def run(command: str, root: Path, timeout: float) -> tuple[int, str]:
    timeout -= KILL_TIME
    if timeout < 1:
        return 124, "no time left in the hook budget"
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    process = subprocess.Popen(command, shell=True, cwd=root, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, **group)
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process)  # children would keep running and hold the output pipe open
        try:
            # A descendant that left the process group can keep the pipe open: do not wait for it.
            process.communicate(timeout=KILL_TIME / 4)
        except subprocess.TimeoutExpired:
            pass
        finally:
            try:
                process.stdout.close()
                process.wait(timeout=1)  # the shell is dead; reap it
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
    if not git_dir:  # never write the state files into the working tree
        return 0, ""
    passed, failed = Path(git_dir) / "ai-gate-pass", Path(git_dir) / "ai-gate-fail"
    status = git(root, "status", "--porcelain=v1", "-uall", "-z", raw=True)
    state = fingerprint(root, command, status)
    if state == read(passed):
        return 0, ""
    if not status and not (read(passed) or read(failed)):
        # First visit with a clean tree: take it as the baseline instead of checking
        # work that no gated session made (a fresh clone, an old repository).
        passed.write_text(state, encoding="utf-8")
        return 0, ""
    again = bool(event.get("stop_hook_active") or event.get("continuationActive"))
    # The agent already continued once for this gate and changed nothing: do not run it again.
    if not (again and state == read(failed)):
        code, output = run(command, root, remaining() - 2)
        if code == 0:
            passed.write_text(state, encoding="utf-8")
            failed.unlink(missing_ok=True)
            return 0, ""
        failed.write_text(state, encoding="utf-8")
    if again:
        # Report and let the turn end instead of looping.
        return REPORTED, f"project-gate: `{command}` still fails; report it to the user."
    tail = "\n".join(output.strip().splitlines()[-TAIL:])
    return 2, (f"project-gate: `{command}` failed (exit {code}). Fix the cause, do not skip "
               f"or weaken checks, then finish.\n{tail}")


def check(event: dict) -> int:
    code, message = check_result(event)
    if message:
        print(message, file=sys.stderr)
    return code


EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ANTIGRAVITY_EDIT_TOOLS = {"write_file", "edit_file"}
VERIFY_SKILLS = {"verification-before-completion", "verify", "verify-web-change"}
SLASH_VERIFY = re.compile(r"^\s*/(?:verification-before-completion|verify|verify-web-change)(?:\s|$)")


def is_verification(name) -> bool:
    # A plugin build of the same skills arrives namespaced, such as `dotfiles-ai:verify`.
    return isinstance(name, str) and name.rsplit(":", 1)[-1] in VERIFY_SKILLS


def is_verification_skill_path(path) -> bool:
    if not isinstance(path, str) or not path:
        return False
    parts = [part for part in path.replace("\\", "/").split("/") if part]
    return len(parts) >= 2 and parts[-1] == "SKILL.md" and parts[-2] in VERIFY_SKILLS


def decode_transcript_arg(value):
    # Antigravity logs tool_calls argument values as JSON-encoded strings inside transcript.jsonl.
    if isinstance(value, str) and len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            decoded = json.loads(value)
            if isinstance(decoded, str):
                return decoded
        except ValueError:
            pass
    return value


def inside(path, root: Path) -> bool:
    if not isinstance(path, str) or not path:
        return False
    try:
        file = Path(path) if Path(path).is_absolute() else root / path
        parts = file.resolve().relative_to(root).parts
    except (OSError, ValueError):
        return False
    # Git metadata and a `.claude/COMMIT_DRAFT` message file, at any depth as the global
    # gitignore matches it, are not project changes.
    return parts[:1] != (".git",) and parts[-2:] != (".claude", "COMMIT_DRAFT")


def command_matches_check(command, check_cmd: str) -> bool:
    if not check_cmd or not isinstance(command, str):
        return False
    return command.strip() == check_cmd.strip()


def reminder_marker(root: Path, session: str, moment: str) -> Path:
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    base = Path(git_dir) / "ai-verify-reminder" if git_dir else Path(tempfile.gettempdir()) / "ai-verify-reminder"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(session)).strip(".") or "session"
    return base / f"{safe}.{moment}"


def last_edit_unverified(transcript: Path, root: Path, check_cmd: str = "") -> str:
    """The id of the last applied edit inside root that no verification followed, or ""."""
    root = root.resolve()
    events, failed = [], set()  # ("edit", id) or ("verify", id), in transcript order
    ag_step_to_id: dict[int, str] = {}
    pending_ag_checks: dict[int, str] = {}
    pending_cc_checks: set[str] = set()
    with transcript.open(encoding="utf-8", errors="replace") as lines:
        for line_no, line in enumerate(lines, 1):
            is_ag_generic = '"GENERIC"' in line and (
                '"ERROR"' in line or '"error"' in line or bool(pending_ag_checks)
            )
            is_cc_result = bool(pending_cc_checks and '"tool_result"' in line)
            if ('"tool_use"' not in line and "<command-name>" not in line
                    and '"is_error":true' not in line and not is_cc_result
                    and '"PLANNER_RESPONSE"' not in line and '"USER_INPUT"' not in line
                    and not is_ag_generic):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            # Antigravity transcript entries (USER_INPUT / PLANNER_RESPONSE / GENERIC).
            if entry.get("type") == "USER_INPUT" and isinstance(entry.get("content"), str):
                if SLASH_VERIFY.match(entry["content"]):
                    events.append(("verify", ""))
                continue
            if entry.get("type") == "GENERIC":
                step = entry.get("step_index")
                exit_code = entry.get("exit_code")
                has_error = entry.get("status") == "ERROR" or bool(entry.get("error"))
                if isinstance(step, int):
                    if step in pending_ag_checks:
                        call_id = pending_ag_checks.pop(step)
                        if (not has_error and entry.get("status") == "DONE"
                                and type(exit_code) is int and exit_code == 0):
                            events.append(("verify", call_id))
                    elif (has_error or (type(exit_code) is int and exit_code != 0)) and step in ag_step_to_id:
                        failed.add(ag_step_to_id[step])
                continue
            if entry.get("type") == "PLANNER_RESPONSE" and isinstance(entry.get("tool_calls"), list):
                step = entry.get("step_index")
                step_id = step if step is not None else f"line{line_no}"
                for idx, call in enumerate(entry["tool_calls"]):
                    if not isinstance(call, dict):
                        continue
                    name = call.get("name")
                    args = call.get("args") if isinstance(call.get("args"), dict) else {}
                    path = decode_transcript_arg(args.get("Path"))
                    call_id = f"ag-{step_id}-{idx}"
                    if name == "read_file" and is_verification_skill_path(path):
                        events.append(("verify", call_id))
                        if isinstance(step, int):
                            ag_step_to_id[step + 1 + idx] = call_id
                    elif (name == "run_command" and isinstance(step, int)
                          and command_matches_check(decode_transcript_arg(args.get("CommandLine")), check_cmd)):
                        # Require positive confirmation (status=DONE and integer exit_code=0)
                        # on the paired GENERIC step so backgrounded or running commands never verify.
                        pending_ag_checks[step + 1 + idx] = call_id
                    elif name in ANTIGRAVITY_EDIT_TOOLS and inside(path, root):
                        events.append(("edit", call_id))
                        if isinstance(step, int):
                            ag_step_to_id[step + 1 + idx] = call_id
                continue
            try:
                message = entry.get("message") or {}
                content = message.get("content")
            except AttributeError:
                continue
            from_user = entry.get("type") == "user" or message.get("role") == "user"
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            for item in content if isinstance(content, list) else []:
                if not isinstance(item, dict):
                    continue
                kind = item.get("type")
                if kind == "text" and from_user:
                    # A typed /verification-before-completion arrives as a user command message.
                    text = item.get("text") or ""
                    if any(f"<command-name>/{name}</command-name>" in text for name in VERIFY_SKILLS):
                        events.append(("verify", ""))
                elif kind == "tool_result":
                    tool_use_id = item.get("tool_use_id")
                    if not isinstance(tool_use_id, str):
                        continue
                    if item.get("is_error") is True:
                        # A denied or failed edit changed nothing.
                        failed.add(tool_use_id)
                        pending_cc_checks.discard(tool_use_id)
                    elif tool_use_id in pending_cc_checks:
                        pending_cc_checks.discard(tool_use_id)
                        events.append(("verify", tool_use_id))
                elif kind == "tool_use":
                    name, args = item.get("name"), item.get("input")
                    args = args if isinstance(args, dict) else {}
                    if name == "Skill" and is_verification(args.get("skill")):
                        events.append(("verify", ""))
                    elif (name in ("Bash", "PowerShell")
                          and isinstance(item.get("id"), str) and item["id"]
                          and not args.get("run_in_background")
                          and command_matches_check(args.get("command"), check_cmd)):
                        pending_cc_checks.add(item["id"])
                    elif name in EDIT_TOOLS and inside(args.get("file_path") or args.get("notebook_path"), root):
                        events.append(("edit", item.get("id") or "edit"))
    for kind, edit in reversed(events):
        if edit and edit in failed:
            continue
        if kind == "verify":
            return ""
        return edit
    return ""


def disabled(root: Path) -> bool:
    return git(root, "config", "--local", "--type=bool", "--get", "ai.remind") == "false"


VERIFY = ("Load `verification-before-completion` for the edits since the last verification "
          "(web work: `verify-web-change` and a browser check with `playwright-cli` or the "
          "client's built-in browser). Rerun only the checks that cover those edits and cite the "
          "earlier passing runs for the rest; do not repeat full suites for a small edit. Size "
          "the review as `engineering-flow` step 7 says: launch the reviewer it names, or state "
          "why none is needed. ")
REMINDERS = {
    "stop": ("project-gate: this session changed files after its last verification. " + VERIFY
             + "Report what ran and end with one line: `Review: small|medium|large -> <reviewer> "
             "or <reason for none>`. If the change is not finished yet, say so instead of "
             "claiming it is done."),
    "commit": ("project-gate: this commit includes edits made after the last verification. "
               + VERIFY + "Commit after the checks pass; a commit is not a verification."),
}
# `git commit` as a command: at the start or after `;`, `&`, `|`, `(` or a new line, with optional
# `VAR=value` prefixes, PowerShell's `&` call operator, a quoted path to git(.exe) and global
# options such as `-C <path>`, `-c <key=value>`, `-P` or `--no-pager`. A mention inside quoted
# text (`rg "git commit"`) is not a command and must not spend the one-shot reminder.
QUOTED = r"""(?:"[^"]*"|'[^']*'|[^\s"';&|])+"""  # one shell word, quotes included
COMMIT = re.compile(
    r"(?:^|[;&|(\n])\s*(?:&\s*)?(?:\w+=" + QUOTED + r"\s+)*"
    r"""(?:"[^"\n]*[\\/])?(?:[^\s"';&|]*[\\/])?git(?:\.exe)?"?"""
    r"(?:\s+-C\s+(?P<path>" + QUOTED + r")|\s+-c\s+" + QUOTED + r"|\s+-[pP]"
    r"|\s+--(?:git-dir|work-tree|namespace)(?:=|\s+)" + QUOTED + r"|\s+--[\w-]+(?:=" + QUOTED + r")?)*"
    r"\s+commit(?![\w-])")


def remind_message(event: dict, moment: str = "stop") -> str | None:
    """Return one reminder when the session edited this repository after its last verification."""
    root = repo(event_cwd(event))
    transcript = Path(event.get("transcript_path") or event.get("transcriptPath") or "")
    if not root or not transcript.is_file() or disabled(root):
        return None
    try:
        edit = last_edit_unverified(transcript, root, setting(root, "ai.check"))
    except (TypeError, ValueError, AttributeError) as error:
        print(f"project-gate: verification reminder skipped: {error}", file=sys.stderr)
        return None
    if not edit:
        return None
    # One reminder per unverified edit and moment; persist under .git/ when available so reboots do not re-trigger.
    session = event.get("session_id") or event.get("conversationId") or transcript.stem
    marker = reminder_marker(root, session, moment)
    if read(marker) == edit:
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(edit, encoding="utf-8")
    return REMINDERS[moment]


def remind(event: dict, moment: str = "stop") -> int:
    message = remind_message(event, moment)
    if not message:
        return 0
    print(message, file=sys.stderr)
    return 2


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
        if code == REPORTED:
            if message:
                print(message, file=sys.stderr)
            print(json.dumps({"decision": "stop"}))
            return 0
        reminder = remind_message(event)
        if reminder:
            print(json.dumps({"decision": "continue", "reason": reminder}))
            return 0
        print(json.dumps({"decision": "stop"}))
        return 0
    code = check(event)
    if code == REPORTED:
        return 0  # the turn ends with the failure report; a reminder now would contradict it
    return code or remind(event)


def session_start(event: dict) -> int:
    """SessionStart: advertise local ai.check / ai.format / ai.remind git config once per session."""
    cwd = event_cwd(event)
    root = repo(cwd) if cwd else None
    parts = []
    if root:
        if check_cmd := setting(root, "ai.check"):
            parts.append(f"ai.check={check_cmd}")
        if format_cmd := setting(root, "ai.format"):
            parts.append(f"ai.format={format_cmd}")
        if disabled(root):
            parts.append("ai.remind=false")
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
    """PreToolUse on Bash|PowerShell (or Antigravity run_command): block one unverified `git commit`."""
    antigravity = is_antigravity(event)
    if antigravity:
        tool_call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
        args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
        command = args.get("CommandLine") if tool_call.get("name") == "run_command" else None
    else:
        command = (event.get("tool_input") or {}).get("command") if event.get("tool_name") in ("Bash", "PowerShell") else None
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
        # `git -C <path> commit` commits in that repository, relative to the session cwd.
        target = Path(event_cwd(event) or ".") / match.group("path").strip("\"'")
        event = {**event, "cwd": str(target)}
    if antigravity:
        message = remind_message(event, "commit")
        print(json.dumps({"decision": "deny", "reason": message} if message else {"decision": "allow"}))
        return 0
    return remind(event, "commit")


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
    if "prettier" in json.dumps(scripts) or any((root / f).exists() for f in (".prettierrc", ".prettierrc.json", "prettier.config.js", "prettier.config.mjs")):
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
        return {"format": format_file, "check": stop, "commit": pre_commit,
                "session-start": session_start}.get(mode, lambda _: 0)(event)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"project-gate: {error}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
