"""Contract tests for the deterministic per-project verification gate in ai/hooks."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

GATE = Path(__file__).resolve().parents[2] / "ai/hooks/project-gate.py"


def load_gate():
    spec = importlib.util.spec_from_file_location("project_gate", GATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] != "Z"
    except FileNotFoundError:
        return False
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False


class GateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "project with spaces"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        (self.repo / "a.txt").write_text("one\n")
        self.git("add", "a.txt")
        self.git("commit", "-qm", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def gate(self, mode, payload=None, env=None):
        event = {"cwd": str(self.repo), **(payload or {})}
        return subprocess.run(
            [sys.executable, str(GATE), mode],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            env={**os.environ, **(env or {})},
        )

    def counting(self, exit_code=0):
        counter = self.repo.parent / "count"
        return counter, self.python(f"import sys; open(r'{counter}', 'a').write('x'); sys.exit({exit_code})")

    def runs(self, counter):
        return len(counter.read_text()) if counter.exists() else 0

    def python(self, code):
        return f'"{Path(sys.executable).as_posix()}" -c "{code}"'


class ProjectGateTest(GateCase):
    def test_unconfigured_repository_has_zero_friction(self):
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(self.gate("commit", {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}).returncode, 0)
        self.assertEqual(self.gate("format", {"tool_input": {"file_path": str(self.repo / "a.txt")}}).returncode, 0)
        self.assertEqual((self.repo / "a.txt").read_text(), "changed\n")

    def test_failing_check_blocks_once_then_lets_the_turn_end(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        self.assertEqual(self.gate("check").returncode, 0, "clean tree: baseline only")
        (self.repo / "a.txt").write_text("changed\n")
        result = self.gate("check")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lint broke", result.stderr)
        self.assertIn("exit 3", result.stderr)
        self.assertEqual(self.gate("check", {"stop_hook_active": True}).returncode, 0)

    def test_commit_runs_ai_check_and_caches_passing_result_for_stop(self):
        counter, cmd = self.counting(exit_code=0)
        self.git("config", "ai.check", cmd)
        self.gate("check")  # clean baseline
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.gate("commit", {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}).returncode, 0)
        self.assertEqual(self.runs(counter), 1)
        # Same tree fingerprint: Stop does not re-run ai.check.
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(self.runs(counter), 1)

    def test_commit_blocks_when_ai_check_fails(self):
        self.git("config", "ai.check", self.python("import sys; print('broken'); sys.exit(1)"))
        self.gate("check")  # baseline
        (self.repo / "a.txt").write_text("changed\n")
        res = self.gate("commit", {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        self.assertEqual(res.returncode, 2)
        self.assertIn("broken", res.stderr)
        # Non-commit command passes without running ai.check.
        self.assertEqual(self.gate("commit", {"tool_name": "Bash", "tool_input": {"command": "rg 'git commit' docs/"}}).returncode, 0)

    def test_passing_check_is_cached_until_the_tree_changes(self):
        counter = self.repo.parent / "count"
        self.git("config", "ai.check", self.python(f"open(r'{counter}', 'a').write('x')"))
        (self.repo / "new.txt").write_text("untracked\n")
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(counter.read_text(), "x")
        (self.repo / "new.txt").write_text("edited untracked\n")
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(counter.read_text(), "xx")

    def test_global_and_included_config_is_ignored(self):
        counter, command = self.counting()
        global_config = self.repo.parent / "global.gitconfig"
        global_config.write_text(f"[ai]\n\tcheck = {command}\n\tformat = {command}\n")
        env = {"GIT_CONFIG_GLOBAL": str(global_config)}
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.gate("check", env=env).returncode, 0)
        self.gate("format", {"tool_input": {"file_path": str(self.repo / "a.txt")}}, env=env)
        self.assertEqual(self.runs(counter), 0)

    def test_commit_and_command_change_are_new_states(self):
        counter, command = self.counting()
        self.git("config", "ai.check", command)
        self.gate("check")
        self.assertEqual(self.runs(counter), 0)
        (self.repo / "a.txt").write_text("changed\n")
        self.git("commit", "-qam", "change")
        self.gate("check")
        self.gate("check")
        self.assertEqual(self.runs(counter), 1)
        self.git("config", "ai.check", command + " --again")
        self.gate("check")
        self.assertEqual(self.runs(counter), 2)
        (self.repo / "a.txt").write_text("checked edit\n")
        self.gate("check")
        self.assertEqual(self.runs(counter), 3)
        (self.repo / "a.txt").write_text("unchecked edit\n")
        self.git("stash", "-q")
        self.gate("check")
        self.assertEqual(self.runs(counter), 4)

    def test_unchanged_failure_is_not_checked_again_in_the_same_stop_cycle(self):
        counter, command = self.counting(exit_code=1)
        self.git("config", "ai.check", command)
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.gate("check").returncode, 2)
        result = self.gate("check", {"stop_hook_active": True})
        self.assertEqual(result.returncode, 0)
        self.assertIn("still fails", result.stderr)
        self.assertEqual(self.runs(counter), 1)

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_timeout_kills_the_whole_process_tree(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + 60
        pid_file = self.repo.parent / "child.pid"
        started = time.monotonic()
        code, _ = gate.run(f"sleep 30 & echo $! > '{pid_file}'; wait", self.repo, gate.KILL_TIME + 1)
        self.assertEqual(code, 124)
        self.assertLess(time.monotonic() - started, gate.KILL_TIME + 1)
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and alive(pid):
            time.sleep(0.05)
        self.assertFalse(alive(pid))

    @unittest.skipIf(os.name == "nt" or not shutil.which("setsid"), "POSIX sessions")
    def test_descendant_outside_group_cannot_hold_hook(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + 60
        pid_file = self.repo.parent / "escaped.pid"
        started = time.monotonic()
        code, _ = gate.run(
            f"setsid sh -c 'echo $$ > \"{pid_file}\"; exec sleep 30' & wait",
            self.repo,
            gate.KILL_TIME + 1,
        )
        try:
            self.assertEqual(code, 124)
            self.assertLess(time.monotonic() - started, 1 + gate.KILL_TIME / 4 + 3)
        finally:
            if pid_file.exists():
                try:
                    os.kill(int(pid_file.read_text()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass

    def test_taskkill_timeout_still_kills_shell(self):
        gate = load_gate()
        process = mock.Mock(pid=4242)
        with mock.patch.object(gate.os, "name", "nt"), mock.patch.object(
            gate.subprocess, "run", side_effect=subprocess.TimeoutExpired("taskkill", 4)
        ):
            gate.kill_tree(process)
        process.kill.assert_called_once()

    def test_no_git_dir_means_no_state_files_in_the_tree(self):
        gate = load_gate()
        self.git("config", "ai.check", self.python("raise SystemExit(1)"))
        (self.repo / "a.txt").write_text("changed\n")
        real = gate.git
        gate.git = lambda root, *args, **kw: "" if args[:2] == ("rev-parse", "--absolute-git-dir") else real(root, *args, **kw)
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            self.assertEqual(gate.check({"cwd": str(self.repo)}), 0)
        finally:
            os.chdir(before)
        self.assertEqual(sorted(p.name for p in self.repo.iterdir() if p.name.startswith("ai-gate")), [])

    def test_format_appends_edited_file_and_ignores_outside_paths(self):
        self.git("config", "ai.format", self.python("import sys; open(sys.argv[1], 'w').write('formatted')"))
        target = self.repo / "a.txt"
        self.assertEqual(self.gate("format", {"tool_input": {"file_path": str(target)}}).returncode, 0)
        self.assertEqual(target.read_text(), "formatted")
        outside = self.repo.parent / "outside.txt"
        outside.write_text("keep")
        self.gate("format", {"tool_input": {"file_path": str(outside)}})
        self.assertEqual(outside.read_text(), "keep")

    def test_commit_with_dash_c_checks_target_repository(self):
        self.git("config", "ai.check", self.python("import sys; print('fail-c'); sys.exit(1)"))
        self.gate("check")
        (self.repo / "a.txt").write_text("changed\n")
        res = self.gate(
            "commit",
            {"cwd": str(self.repo.parent), "tool_name": "PowerShell",
             "tool_input": {"command": '& git -C "project with spaces" --no-pager commit -m x'}},
        )
        self.assertEqual(res.returncode, 2)
        self.assertIn("fail-c", res.stderr)

    def test_suggest_reads_package_scripts(self):
        (self.repo / "package.json").write_text(
            json.dumps({"scripts": {"lint": "eslint .", "typecheck": "vue-tsc", "dev": "nuxt dev"}})
        )
        (self.repo / "pnpm-lock.yaml").write_text("")
        (self.repo / ".prettierrc").write_text("{}")
        result = subprocess.run([sys.executable, str(GATE), "suggest", str(self.repo)], capture_output=True, text=True)
        self.assertIn("pnpm lint && pnpm typecheck", result.stdout)
        self.assertIn("pnpm exec prettier --write --ignore-unknown", result.stdout)

    def test_antigravity_protojson_commit_stop_and_session_start(self):
        self.assertEqual(json.loads(self.gate("session-start", {"hookEventName": "SessionStart"}).stdout), {})
        self.git("config", "ai.check", self.python("import sys; print('ag broke'); sys.exit(2)"))
        self.git("config", "ai.format", self.python("import sys; pass"))
        ss = json.loads(self.gate("session-start", {"hookEventName": "SessionStart"}).stdout)
        msg = ss["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("ai.check=", msg)
        self.assertIn("ai.format=", msg)
        # Clean baseline allows commit and stop.
        self.assertEqual(
            json.loads(self.gate("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL"}).stdout),
            {"decision": "stop"},
        )
        (self.repo / "a.txt").write_text("changed\n")
        deny = json.loads(
            self.gate(
                "commit",
                {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}},
            ).stdout
        )
        self.assertEqual(deny["decision"], "deny")
        self.assertIn("ag broke", deny["reason"])
        cont = json.loads(
            self.gate("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL", "continuationActive": False}).stdout
        )
        self.assertEqual(cont["decision"], "continue")
        self.assertEqual(
            json.loads(
                self.gate("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL", "continuationActive": True}).stdout
            ),
            {"decision": "stop"},
        )
        self.assertEqual(
            json.loads(
                self.gate("check", {"hookEventName": "Stop", "terminationReason": "USER_CANCELED"}).stdout
            ),
            {"decision": "stop"},
        )


if __name__ == "__main__":
    unittest.main()
