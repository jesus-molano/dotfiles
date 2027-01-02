"""Contract tests for the T3 Code thread webhook, against a local server and a fake `t3`."""
import contextlib
import http.server
import importlib.util
import io
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HOOK = Path(__file__).resolve().parents[2] / "ai/hooks/t3-updates-webhook.py"
SECRET = "fake-secret-for-tests"
THREAD = "mcp:launch:abc"


def load_hook():
    spec = importlib.util.spec_from_file_location("t3_updates_webhook", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Receiver(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received.append((dict(self.headers), json.loads(body)))
        time.sleep(self.server.delay)
        self.send_response(self.server.status)
        if self.server.status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()

    def do_GET(self):
        self.server.received.append(("redirected", self.path))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipIf(os.name == "nt", "Linux-only hook")
class WebhookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        self.server.received, self.server.status, self.server.delay = [], 200, 0
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        config = self.home / ".config/t3-updates"
        config.mkdir(parents=True)
        (config / "url").write_text(f"http://127.0.0.1:{self.server.server_port}/hook\n")
        (config / "secret").write_text(SECRET + "\n")
        (self.home / "userdata").mkdir()
        (self.home / "userdata/environment-id").write_text("env-1")
        (self.home / "bin").mkdir()
        self.repo = self.home / ".sample"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:{os.environ['PATH']}",
                    "T3CODE_HOME": str(self.home), "T3CODE_THREAD_ID": THREAD}
        self.hook = load_hook()
        self.hook.END_DELAYS = self.hook.REQUEST_DELAYS = (0, 0, 0)
        self.hook.RETRY_DELAYS = (0,)

    def fake_t3(self, messages=(), **fields):
        thread = {"threadId": THREAD, "title": "A title", "link": "https://app.t3.codes/threads/env-1/x",
                  "status": "completed", "latestRunId": "run-1", "pendingRequestCount": 0, **fields}
        cli = self.home / "bin/t3"
        cli.write_text("#!/bin/sh\ncat <<'EOF'\n" + json.dumps({"thread": thread, "messages": list(messages)}) + "\nEOF\n")
        cli.chmod(0o755)

    def deliver(self, reason="completed", summary="", **job):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.hook.deliver({"threadId": THREAD, "cwd": str(self.repo), "reason": reason, "summary": summary, **job})

    def run_hook(self, event, **env):
        return subprocess.run([sys.executable, str(HOOK)], input=event if isinstance(event, str) else json.dumps(event),
                              env={**self.env, **env}, capture_output=True, text=True, timeout=10)

    def wait_for(self, count):
        deadline = time.time() + 10
        while len(self.server.received) < count and time.time() < deadline:
            time.sleep(0.05)
        return [body for _, body in self.server.received]

    def reasons(self):
        return [body["reason"] for _, body in self.server.received]

    def test_hook_process_sends_the_whole_contract(self):
        self.fake_t3()
        result = self.run_hook({"hook_event_name": "Stop", "cwd": str(self.repo), "last_assistant_message": "All\n done"})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.wait_for(1), [{
            "project": "sample", "threadId": THREAD, "threadTitle": "A title",
            "link": "https://app.t3.codes/threads/env-1/x", "reason": "completed", "summary": "All done"}])
        headers = self.server.received[0][0]
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(headers["Content-Type"], "application/json")

    def test_hook_always_exits_zero_and_ignores_other_sessions(self):
        self.fake_t3()
        stop = {"hook_event_name": "Stop"}
        for event, env in (("not json", {}), ("[]", {}), (stop, {"T3CODE_THREAD_ID": ""}),
                           ({"hook_event_name": "SubagentStop"}, {}),
                           (stop, {"XDG_CONFIG_HOME": str(self.home / "missing")})):
            result = self.run_hook(event, **env)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
        time.sleep(0.5)
        self.assertEqual(self.server.received, [])

    def test_events_map_to_reasons(self):
        question = {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": "Which one?"}]}}
        for event, expected in (
            ({"hook_event_name": "StopFailure", "error": "rate_limit"}, ("error", "rate_limit")),
            ({"hook_event_name": "PreToolUse", **question}, ("pending_question", "Which one?")),
            ({"hook_event_name": "PermissionRequest", **question}, ("pending_question", "Which one?")),
            ({"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "x TOKEN"}},
             ("pending_approval", "Bash")),
            ({"hook_event_name": "Notification", "notification_type": "permission_prompt"}, ("pending_approval", "")),
            ({"hook_event_name": "Notification", "notification_type": "elicitation_dialog"}, ("pending_question", "")),
            ({"hook_event_name": "Notification", "notification_type": "idle_prompt"}, None),
            ({"hook_event_name": "PreToolUse", "tool_name": "Bash"}, None),
        ):
            self.assertEqual(self.hook.classify(event), expected)
        self.assertEqual(len(self.hook.classify({"hook_event_name": "Stop", "last_assistant_message": "a" * 999})[1]), 200)

    def test_same_run_is_sent_once_and_a_new_run_again(self):
        self.fake_t3()
        self.deliver()
        self.deliver()
        self.fake_t3(latestRunId="run-2")
        self.deliver()
        self.assertEqual(self.reasons(), ["completed", "completed"])

    def test_completed_waits_for_t3(self):
        for state in ({"status": "running"}, {"status": "interrupted"}, {"status": "waiting"},
                      {"pendingBackgroundTasks": [{"id": "1"}]}, {"blockedOnThreadWait": True},
                      {"relationshipToParent": "subagent"}):
            self.fake_t3(**state)
            self.deliver()
        self.assertEqual(self.server.received, [])
        self.fake_t3(status="failed")
        self.deliver()
        self.assertEqual(self.reasons(), ["error"])

    def test_a_thread_that_starts_another_run_has_not_ended(self):
        states = [None, {"status": "running", "latestRunId": "run-1"}, {"status": "completed", "latestRunId": "run-2"}]
        with mock.patch.object(self.hook, "t3_thread", side_effect=states):
            self.assertEqual(self.hook.settle(THREAD, "completed")[0], None)

    def test_only_the_last_stop_of_a_reopened_turn_is_sent(self):
        self.fake_t3()
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.hook.turn_marker(THREAD).write_text("2")
        self.deliver(summary="draft", stop="1")
        self.deliver(summary="final", stop="2")
        self.assertEqual([body["summary"] for _, body in self.server.received], ["final"])

    def test_an_open_question_is_not_an_approval(self):
        self.fake_t3(status="running", pendingRequestCount=1, pendingQuestionRequestIds=["q1"])
        self.deliver("pending_approval")
        self.assertEqual(self.server.received, [])

    def test_each_permission_request_is_sent_but_not_its_echo(self):
        self.fake_t3(status="running", pendingRequestCount=1)
        for is_new in (True, False, True):
            self.deliver("pending_approval", isNew=is_new)
        self.assertEqual(self.reasons(), ["pending_approval"] * 2)

    def test_requests_need_a_pending_one_in_t3(self):
        self.fake_t3(status="running")
        self.deliver("pending_approval")
        self.assertEqual(self.server.received, [])
        self.fake_t3(status="running", pendingRequestCount=1, relationshipToParent="subagent")
        self.deliver("pending_approval")
        self.deliver("pending_approval")
        for request in ("q1", "q1", "q2"):
            self.fake_t3(status="running", pendingRequestCount=1, pendingQuestionRequestIds=[request])
            self.deliver("pending_question")
        self.assertEqual(self.reasons(), ["pending_approval", "pending_question", "pending_question"])

    def test_without_the_t3_cli_it_sends_what_it_knows(self):
        cli = self.home / "bin/t3"
        cli.write_text("#!/bin/sh\nexit 1\n")
        cli.chmod(0o755)
        self.deliver()
        self.assertEqual(self.server.received[0][1], {
            "project": "sample", "threadId": THREAD, "reason": "completed",
            "link": "https://app.t3.codes/threads/env-1/mcp%3Alaunch%3Aabc"})

    def test_project_name_from_a_linked_worktree(self):
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        subprocess.run([*git, "worktree", "add", "-q", str(self.home / "t3-123")], check=True, capture_output=True)
        self.assertEqual(self.hook.project_name(str(self.home / "t3-123")), "sample")
        self.assertEqual(self.hook.project_name(str(self.home / "bin")), "bin")

    def test_failures_are_recorded_without_secrets_and_can_be_retried(self):
        self.fake_t3()
        self.server.status = 302
        self.deliver()
        self.server.status = 500
        self.deliver()
        self.assertEqual(len(self.server.received), 2, "a redirect must not be followed")
        self.server.delay, self.hook.POST_TIMEOUT = 0.5, 0.1
        self.deliver()
        state = self.home / ".local/state/t3-updates"
        self.assertEqual(json.loads((state / "sent.json").read_text())["last"]["status"], "TimeoutError")
        self.server.status, self.server.delay, self.hook.POST_TIMEOUT = 200, 0, 3
        self.deliver()
        self.assertEqual(json.loads((state / "sent.json").read_text())["last"]["status"], 200)
        stored = "".join(path.read_text() for path in state.iterdir())
        self.assertNotIn(SECRET, stored)
        self.assertNotIn("127.0.0.1", stored)

    def test_plain_http_never_leaves_the_machine(self):
        (self.home / ".config/t3-updates/url").write_text("http://example.invalid/hook")
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(self.hook.post({}), "InsecureUrl")
            (self.home / ".config/t3-updates/url").write_text("https://example.invalid/hook")
            (self.home / ".config/t3-updates/secret").write_text("\n")
            self.assertEqual(self.hook.post({}), "MissingSecret")

    def database(self, runs=(), requests=()):
        path = self.home / "userdata/statev2.sqlite"
        path.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE projection_projects (project_id, workspace_root);
                CREATE TABLE orchestration_v2_projection_threads (thread_id, project_id, default_provider);
                CREATE TABLE orchestration_v2_projection_runs (run_id, thread_id, provider, status, completed_at);
                CREATE TABLE orchestration_v2_projection_runtime_requests
                    (runtime_request_id, thread_id, provider_turn_id, kind, status, created_at);
                CREATE TABLE orchestration_v2_projection_provider_turns (provider_turn_id, provider_thread_id);
                CREATE TABLE orchestration_v2_projection_provider_threads (provider_thread_id, provider);""")
            db.execute("INSERT INTO projection_projects VALUES ('p', ?)", (str(self.repo),))
            db.execute("INSERT INTO orchestration_v2_projection_threads VALUES (?, 'p', 'claudeAgent')", (THREAD,))
            for provider in ("antigravity", "claudeAgent"):
                db.execute("INSERT INTO orchestration_v2_projection_provider_turns VALUES (?, ?)", (provider, provider))
                db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?, ?)", (provider, provider))
            db.executemany("INSERT INTO orchestration_v2_projection_runs VALUES (?, ?, ?, ?, ?)",
                           [(run, THREAD, provider, status, self.iso(at)) for run, provider, status, at in runs])
            db.executemany("INSERT INTO orchestration_v2_projection_runtime_requests VALUES (?, ?, ?, ?, ?, ?)",
                           [(name, THREAD, turn, kind, status, self.iso(at)) for name, turn, kind, status, at in requests])
            db.commit()

    @staticmethod
    def iso(at):
        return time.strftime("%Y-%m-%dT%H:%M:%S.500Z", time.gmtime(at))

    def poll(self, attempts, now=1000):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.hook.poll(attempts, now - 100, now)

    def test_watcher_reports_ended_runs_of_providers_without_hooks(self):
        cases = (("old", "antigravity", "completed", 800), ("run-1", "antigravity", "completed", 950),
                 ("claude", "claudeAgent", "completed", 950), ("cut", "antigravity", "interrupted", 950))
        self.database(runs=cases)
        self.fake_t3(worktreePath=None, messages=[{"role": "assistant", "text": "All done"}])
        seen = {}
        self.poll(seen)
        self.poll(seen)
        self.poll({})
        self.assertEqual([body for _, body in self.server.received], [{
            "project": "sample", "threadId": THREAD, "threadTitle": "A title", "reason": "completed",
            "link": "https://app.t3.codes/threads/env-1/x", "summary": "All done"}])
        self.assertEqual(set(seen), {"run-1"})

    def test_watcher_skips_superseded_paused_and_child_runs(self):
        self.database(runs=[("run-1", "antigravity", "completed", 950)])
        for state in ({"latestRunId": "run-2"}, {"pendingBackgroundTasks": [{}]}, {"relationshipToParent": "subagent"},
                      {"delegatedFrom": {"threadId": "parent"}}):
            self.fake_t3(**state)
            self.poll({})
        self.assertEqual(self.server.received, [])
        self.fake_t3(status="failed")
        self.poll({})
        self.assertEqual(self.reasons(), ["error"])

    def test_watcher_reports_each_open_request_once(self):
        self.database(requests=[("q1", "antigravity", "user_input", "pending", 950),
                                ("a1", "antigravity", "command", "pending", 951),
                                ("a2", "antigravity", "command", "pending", 952),
                                ("done", "antigravity", "command", "resolved", 950),
                                ("just-now", "antigravity", "command", "pending", 999),
                                ("claude", "claudeAgent", "user_input", "pending", 950),
                                ("claude-no-turn", None, "command", "pending", 950)])
        self.fake_t3(status="running", pendingRequestCount=3)
        self.poll({})
        self.poll({})
        self.assertEqual(self.reasons(), ["pending_question", "pending_approval", "pending_approval"])

    def test_watcher_retries_until_t3_answers_then_gives_up(self):
        self.database(runs=[("run-1", "antigravity", "completed", 950)])
        (self.home / "bin/t3").write_text("#!/bin/sh\nexit 1\n")
        (self.home / "bin/t3").chmod(0o755)
        seen = {}
        self.poll(seen)
        self.assertEqual(seen, {"run-1": 1})
        self.fake_t3()
        self.poll(seen)
        self.assertEqual(self.reasons(), ["completed"])
        gone = {"run-1": self.hook.WATCH_ATTEMPTS}
        with mock.patch.object(self.hook, "handle") as handle:
            self.poll(gone)
        handle.assert_not_called()

    def test_watcher_retries_only_when_the_connection_never_opened(self):
        self.database(runs=[("run-1", "antigravity", "completed", 950)])
        self.fake_t3()
        for status, tries in (("URLError", 1), ("TimeoutError", self.hook.WATCH_ATTEMPTS), (500, self.hook.WATCH_ATTEMPTS)):
            seen = {}
            with mock.patch.object(self.hook, "post", return_value=status):
                self.poll(seen)
            self.assertEqual(seen, {"run-1": tries})
        (self.home / ".config/t3-updates/url").write_text("http://127.0.0.1:1/hook")
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(self.hook.post({}), "URLError")

    def test_a_child_of_a_linked_machine_reports_only_its_requests(self):
        self.fake_t3(delegatedFrom={"threadId": "parent"}, pendingRequestCount=1)
        self.deliver()
        self.deliver("pending_approval")
        self.assertEqual(self.reasons(), ["pending_approval"])

    def test_watcher_looks_back_from_its_last_good_poll(self):
        class Stop(BaseException):
            pass
        windows = []

        def poll(attempts, since, now):
            windows.append((since, now))
            if len(windows) == 2:
                raise sqlite3.OperationalError("locked")
        clock = iter([1000, 2000, 3000, 9000])
        with mock.patch.object(self.hook, "poll", poll), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(self.hook.time, "time", lambda: next(clock)), \
                mock.patch.object(self.hook.time, "sleep", side_effect=[None, None, Stop]), self.assertRaises(Stop):
            self.hook.watch()
        self.assertEqual(windows, [(1000, 2000), (1880, 3000), (1880, 9000)])

    def test_watcher_reports_an_unknown_database_once_and_goes_on(self):
        class Stop(BaseException):
            pass
        errors = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stderr(errors), \
                mock.patch.object(self.hook.time, "sleep", side_effect=[None, None, Stop]), self.assertRaises(Stop):
            self.hook.watch()
        self.assertEqual(errors.getvalue().count("OperationalError"), 1)

    def test_manual_test_prints_only_the_status(self):
        self.fake_t3(status="running")
        output = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output):
            self.hook.main(["--test", "Hello"])
        self.assertEqual(output.getvalue(), "200\n")
        self.assertEqual(self.server.received[0][1]["summary"], "Hello")


if __name__ == "__main__":
    unittest.main()
