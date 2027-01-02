#!/usr/bin/env python3
"""Tell the t3-updates webhook when a T3 Code thread ends, fails or waits for its user.

Registered as a Claude Code hook by scripts/sync-ai.py (Linux only). Outside a T3 Code
thread, or without ~/.config/t3-updates/{url,secret}, it does nothing. The hook returns at
once and a detached worker does the delivery, so a thread never waits for it.

`--watch` is the t3-updates-watch.service loop for every other provider: T3 Code loads no
hooks for Antigravity, so it follows the T3 database instead.

`--test [summary]` sends one "completed" event for the current thread and prints only the
HTTP status.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

POST_TIMEOUT = 3
SUMMARY_LIMIT = 200
# A Stop hook running beside this one (project-gate) may hold the turn open for 300 s or
# reopen it, so "completed" waits until T3 itself reports the run as over.
END_DELAYS = (1, 2, 3, 5, 8, 13, 20) + (30,) * 10
# T3 registers a request shortly after the hook fires; in full-access it answers approvals
# by itself, and those never become pending.
REQUEST_DELAYS = (0.5, 1, 1, 2, 3, 3)
RETRY_DELAYS = (1, 2)
ACTIVE = {"preparing", "queued", "starting", "running"}
# Claude reports one approval twice: PermissionRequest at once, Notification about 6 s later.
REPEAT_WINDOW = 30
KEEP_SENT = 7 * 24 * 3600
# The watcher leaves this provider to its hooks.
HOOKED_PROVIDER = "claudeAgent"
WATCH_INTERVAL = 5
# T3 writes a row slightly after the time it carries, so each poll looks back over this span.
WATCH_OVERLAP = 120
WATCH_ATTEMPTS = 5
# In full-access T3 answers approvals by itself almost at once; those need nobody.
REQUEST_GRACE = 2
QUESTION_NOTIFICATIONS = {"elicitation_dialog", "elicitation_url_dialog"}


def config_file(name):
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "t3-updates" / name


def shorten(text):
    text = " ".join(text.split()) if isinstance(text, str) else ""
    return text if len(text) <= SUMMARY_LIMIT else text[:SUMMARY_LIMIT - 1].rstrip() + "…"


def classify(event):
    """Return (reason, summary) for a hook event, or None when nobody needs to know."""
    name = event.get("hook_event_name")
    tool = event.get("tool_name")
    if name == "Stop":
        return "completed", shorten(event.get("last_assistant_message"))
    if name == "StopFailure":
        return "error", shorten(event.get("error"))
    if tool == "AskUserQuestion" and name in {"PreToolUse", "PermissionRequest"}:
        questions = (event.get("tool_input") or {}).get("questions") or [{}]
        return "pending_question", shorten(questions[0].get("question"))
    if name == "PermissionRequest":
        # Only the tool name: its input can carry commands with private values.
        return "pending_approval", shorten(tool)
    if name == "Notification":
        kind = event.get("notification_type")
        if kind == "permission_prompt":
            return "pending_approval", ""
        if kind in QUESTION_NOTIFICATIONS:
            return "pending_question", ""
    return None


def t3_thread(thread_id):
    """Thread state from the public T3 CLI, or None when it cannot answer."""
    cli = shutil.which("t3") or str(Path.home() / ".local/bin/t3")
    try:
        result = subprocess.run([cli, "thread", "show", thread_id, "--json", "--messages", "1"],
                                capture_output=True, text=True, timeout=10)
        shown = json.loads(result.stdout)
        last = (shown.get("messages") or [{}])[-1]
        return {**shown["thread"], "lastReply": last.get("text") if last.get("role") == "assistant" else ""}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def waits_for(thread, reason):
    """Whether T3 holds a pending request of this kind. Claude also announces an unanswered
    question as a permission prompt, so approvals count only requests that are not questions."""
    pending = thread.get("pendingRequestCount") or 0
    if reason == "pending_approval":
        pending -= len(thread.get("pendingQuestionRequestIds") or ())
    return pending > 0


def settle(thread_id, reason):
    """Wait for T3 to confirm the event. Returns (reason or None, thread state or None)."""
    thread = t3_thread(thread_id)
    for delay in RETRY_DELAYS:
        if thread is not None:
            break
        time.sleep(delay)
        thread = t3_thread(thread_id)
    if thread is None or reason == "error":
        return reason, thread
    if reason.startswith("pending_"):
        for delay in REQUEST_DELAYS:
            if waits_for(thread, reason):
                return reason, thread
            time.sleep(delay)
            thread = t3_thread(thread_id) or thread
        return (reason if waits_for(thread, reason) else None), thread
    run = thread.get("latestRunId")
    for delay in END_DELAYS:
        if run and thread.get("latestRunId") != run:
            # The next run already started: the thread goes on, and that run has its own Stop.
            return None, thread
        if thread.get("status") not in ACTIVE:
            break
        time.sleep(delay)
        thread = t3_thread(thread_id) or thread
    return end_reason(thread), thread


def is_delegated(thread):
    """A child of another thread, here or on a linked machine: its end is reported to that
    thread, while its requests still need the user."""
    return thread.get("relationshipToParent") == "subagent" or bool(thread.get("delegatedFrom"))


def end_reason(thread):
    """"completed", "error", or None while the thread is paused or was interrupted."""
    if thread.get("status") == "failed":
        return "error"
    paused = thread.get("pendingBackgroundTasks") or thread.get("blockedOnThreadWait")
    return "completed" if thread.get("status") in {"completed", "idle"} and not paused else None


def project_name(cwd):
    """Repository name even from a linked worktree, whose own folder is a generated id."""
    if not cwd:
        return ""
    try:
        common = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=5)
        path = Path(common.stdout.strip()) if common.returncode == 0 else Path(cwd)
    except (OSError, subprocess.SubprocessError):
        path = Path(cwd)
    return (path.parent if path.name == ".git" else path).name.lstrip(".").removesuffix(".git")


def thread_link(thread_id):
    home = os.environ.get("T3CODE_HOME") or Path.home() / ".t3"
    try:
        environment = (Path(home) / "userdata/environment-id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    quoted = urllib.parse.quote(thread_id, safe="")
    return f"https://app.t3.codes/threads/{environment}/{quoted}" if environment else ""


def build_payload(thread_id, cwd, reason, summary, thread):
    thread = thread or {}
    fields = {
        "project": project_name(cwd or thread.get("worktreePath")),
        "threadId": thread_id,
        "threadTitle": thread.get("title"),
        "link": thread.get("link") or thread_link(thread_id),
        "reason": reason,
        "summary": summary,
    }
    return {key: value for key, value in fields.items() if value}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would forward the bearer token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


def post(payload):
    """Send the event; return the HTTP status or an error class name, never its message,
    which can include the URL."""
    try:
        url = config_file("url").read_text(encoding="utf-8").strip()
        secret = config_file("secret").read_text(encoding="utf-8").strip()
        parts = urllib.parse.urlsplit(url)
        local = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost"}
        if not (local or (parts.scheme == "https" and parts.hostname)):
            return "InsecureUrl"
        if not secret:
            return "MissingSecret"
        request = urllib.request.Request(url, method="POST", data=json.dumps(payload).encode(), headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
            "User-Agent": "t3-updates-webhook",
        })
        with urllib.request.build_opener(NoRedirect).open(request, timeout=POST_TIMEOUT) as response:
            return response.status
    except urllib.error.HTTPError as error:
        error.close()
        return error.code
    except Exception as error:
        return type(error).__name__


def event_key(payload, thread, is_new):
    """Identity of an event and how long a repeat of it is ignored (0 when it is surely new)."""
    thread = thread or {}
    requests = thread.get("requestIds") or (
        thread.get("pendingQuestionRequestIds") if payload["reason"] == "pending_question" else None)
    ended = payload["reason"] in {"completed", "error"} and thread.get("latestRunId")
    identity = [payload["threadId"], payload["reason"], sorted(requests) if requests else ended or None]
    digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    if requests or ended:
        return digest, KEEP_SENT
    return digest, 0 if is_new else REPEAT_WINDOW


def state_folder():
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    folder = Path(base) / "t3-updates"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def turn_marker(thread_id):
    return state_folder() / f"stop-{hashlib.sha256(thread_id.encode()).hexdigest()[:16]}"


def deliver_once(payload, thread, is_new=False):
    """Post unless the same event was already sent. The ledger keeps hashes and the last
    status only."""
    folder = state_folder()
    ledger = folder / "sent.json"
    key, window = event_key(payload, thread, is_new)
    with open(folder / "lock", "w", encoding="utf-8") as lock:
        # Held during the POST so a simultaneous duplicate sees its outcome.
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            sent = json.loads(ledger.read_text(encoding="utf-8"))["sent"]
        except (OSError, ValueError, KeyError, TypeError):
            sent = {}
        now = time.time()
        if now - sent.get(key, 0) < window:
            return None
        status = post(payload)
        sent = {name: at for name, at in sent.items() if now - at < KEEP_SENT}
        if isinstance(status, int) and 200 <= status < 300:
            sent[key] = now
        partial = folder / "sent.json.tmp"
        partial.write_text(json.dumps({"sent": sent, "last": {
            "at": int(now), "reason": payload["reason"], "status": status}}), encoding="utf-8")
        partial.replace(ledger)
        return status


def deliver(job):
    reason, thread = settle(job["threadId"], job["reason"])
    if reason is None:
        return
    if job.get("stop") and turn_marker(job["threadId"]).read_text(encoding="utf-8") != job["stop"]:
        # Another Stop hook reopened the turn, so a later Stop carries the final summary.
        return
    if is_delegated(thread or {}) and not reason.startswith("pending_"):
        return
    deliver_once(build_payload(job["threadId"], job["cwd"], reason, job["summary"], thread), thread,
                 is_new=job.get("isNew", False))


def t3_events(since, now):
    """Ended runs and open requests of providers without hooks, oldest first. The database is
    private to T3: it only tells what to look at, and the T3 CLI confirms ended threads."""
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    stamp = [time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at)) for at in (since, now - REQUEST_GRACE)]
    # Opened on every poll because T3 replaces the file when it compacts it.
    database = sqlite3.connect(f"file:{urllib.parse.quote(str(home / 'userdata/statev2.sqlite'))}?mode=ro",
                               uri=True, timeout=2)
    try:
        return database.execute("""
            SELECT 'run', r.run_id, r.thread_id, r.status, r.completed_at AS at, p.workspace_root
            FROM orchestration_v2_projection_runs r
            JOIN orchestration_v2_projection_threads t ON t.thread_id = r.thread_id
            LEFT JOIN projection_projects p ON p.project_id = t.project_id
            WHERE r.completed_at >= ?1 AND r.status IN ('completed', 'failed') AND r.provider <> ?3
            UNION ALL
            SELECT 'request', q.runtime_request_id, q.thread_id, q.kind, q.created_at, p.workspace_root
            FROM orchestration_v2_projection_runtime_requests q
            JOIN orchestration_v2_projection_threads t ON t.thread_id = q.thread_id
            LEFT JOIN projection_projects p ON p.project_id = t.project_id
            LEFT JOIN orchestration_v2_projection_provider_turns u ON u.provider_turn_id = q.provider_turn_id
            LEFT JOIN orchestration_v2_projection_provider_threads o ON o.provider_thread_id = u.provider_thread_id
            WHERE q.created_at BETWEEN ?1 AND ?2 AND q.status = 'pending'
                AND COALESCE(o.provider, t.default_provider) <> ?3
            ORDER BY at""", (*stamp, HOOKED_PROVIDER)).fetchall()
    finally:
        database.close()


def handle(event):
    """Deliver one watched event. Returns False when a later poll should try again."""
    source, event_id, thread_id, detail, _, workspace = event
    thread = t3_thread(thread_id)
    if thread is None:
        return False
    if source == "request":
        reason = "pending_question" if detail == "user_input" else "pending_approval"
        summary = "" if detail == "user_input" else shorten(detail)
        thread["requestIds"] = [event_id]
    else:
        reason, summary = end_reason(thread), shorten(thread.get("lastReply"))
        if reason is None or thread.get("latestRunId") != event_id or is_delegated(thread):
            return True
        if reason == "error":
            summary = ""
    cwd = thread.get("worktreePath") or workspace
    # URLError means the connection never opened, as just after a resume, so a repeat is safe.
    return deliver_once(build_payload(thread_id, cwd, reason, summary, thread), thread) != "URLError"


def poll(attempts, since, now):
    """Handle what is new. `attempts` maps event ids to tries, and keeps each one from repeating."""
    for event in t3_events(since, now):
        tries = attempts.get(event[1], 0)
        if tries < WATCH_ATTEMPTS:
            attempts[event[1]] = WATCH_ATTEMPTS if handle(event) else tries + 1


def watch():
    started, attempts, problem = time.time(), {}, None
    last = started
    while True:
        now = time.time()
        try:
            # Counted from the last good poll, so a suspend or a long failure loses nothing.
            poll(attempts, max(started, last - WATCH_OVERLAP), now)
            last, current = now, None
        except (sqlite3.Error, OSError) as error:
            # A T3 update can change its private tables: say so once, and keep trying.
            current = f"{type(error).__name__}: {error}" if isinstance(error, sqlite3.Error) else type(error).__name__
        if current != problem:
            print(current or "T3 database readable again", file=sys.stderr, flush=True)
            problem = current
        time.sleep(WATCH_INTERVAL)


def hook():
    event = json.load(sys.stdin)
    thread_id = os.environ.get("T3CODE_THREAD_ID", "").strip()
    found = classify(event)
    if not (thread_id and found and config_file("url").is_file() and config_file("secret").is_file()):
        return
    job = {"threadId": thread_id, "cwd": event.get("cwd") or os.getcwd(), "reason": found[0], "summary": found[1],
           # Claude fires this once per approval; only its later Notification is an echo.
           "isNew": found[0] == "pending_approval" and event.get("hook_event_name") == "PermissionRequest"}
    if found[0] == "completed":
        job["stop"] = str(time.time_ns())
        turn_marker(thread_id).write_text(job["stop"], encoding="utf-8")
    worker = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--deliver"], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
    worker.stdin.write(json.dumps(job))
    worker.stdin.close()


def main(args):
    if args[:1] == ["--test"]:
        thread_id = os.environ.get("T3CODE_THREAD_ID", "").strip()
        if not thread_id:
            print("Run it inside a T3 Code thread")
            return
        summary = shorten(" ".join(args[1:]))
        print(post(build_payload(thread_id, os.getcwd(), "completed", summary, t3_thread(thread_id))))
    elif args[:1] == ["--deliver"]:
        deliver(json.load(sys.stdin))
    else:
        hook()


if __name__ == "__main__":
    if sys.argv[1:] == ["--watch"]:
        watch()
    try:
        main(sys.argv[1:])
    except Exception:
        # A notification must never fail or block the thread that triggered it.
        pass
    sys.exit(0)
