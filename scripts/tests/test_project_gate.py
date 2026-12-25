"""Contract tests for the per-project verification gate in ai/hooks."""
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
    """True while the process exists and is not a zombie waiting for its parent."""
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
        # The user's global config may sign commits through an agent that a sandbox cannot reach.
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
        return subprocess.run([sys.executable, str(GATE), mode], input=json.dumps(event),
                              capture_output=True, text=True, env={**os.environ, **(env or {})})

    def counting(self, exit_code=0):
        """A check command that appends to a counter file, then exits with exit_code."""
        counter = self.repo.parent / "count"
        return counter, self.python(f"import sys; open(r'{counter}', 'a').write('x'); sys.exit({exit_code})")

    def runs(self, counter):
        return len(counter.read_text()) if counter.exists() else 0

    def python(self, code):
        return f'"{Path(sys.executable).as_posix()}" -c "{code}"'


class ProjectGateTest(GateCase):
    def test_unconfigured_repository_is_never_touched(self):
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.gate("check").returncode, 0)
        self.assertEqual(self.gate("format", {"tool_input": {"file_path": str(self.repo / "a.txt")}}).returncode, 0)
        self.assertEqual((self.repo / "a.txt").read_text(), "changed\n")

    def test_failing_check_blocks_once_then_lets_the_turn_end(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        self.assertEqual(self.gate("check").returncode, 0, "clean tree: nothing to check")
        (self.repo / "a.txt").write_text("changed\n")
        result = self.gate("check")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lint broke", result.stderr)
        self.assertIn("exit 3", result.stderr)
        self.assertEqual(self.gate("check", {"stop_hook_active": True}).returncode, 0)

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
        self.gate("check")  # first visit, clean tree: the baseline, not checked
        self.assertEqual(self.runs(counter), 0)
        (self.repo / "a.txt").write_text("changed\n")
        self.git("commit", "-qam", "change")  # clean tree, new HEAD: still unchecked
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
        self.git("stash", "-q")  # clean tree, but not the state that passed last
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
        (self.repo / "a.txt").write_text("attempted fix\n")
        self.assertEqual(self.gate("check", {"stop_hook_active": True}).returncode, 0)
        self.assertEqual(self.runs(counter), 2)

    @unittest.skipIf(os.name == "nt", "POSIX process groups; Windows uses taskkill /T")
    def test_timeout_kills_the_whole_process_tree(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + 60
        pid_file = self.repo.parent / "child.pid"
        started = time.monotonic()
        code, output = gate.run(f"sleep 30 & echo $! > '{pid_file}'; wait", self.repo, gate.KILL_TIME + 1)
        self.assertEqual(code, 124)
        self.assertLess(time.monotonic() - started, gate.KILL_TIME + 1, "a child held the output pipe open")
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and alive(pid):
            time.sleep(0.05)
        self.assertFalse(alive(pid), "the background child survived the timeout")

    @unittest.skipIf(os.name == "nt" or not shutil.which("setsid"), "POSIX sessions")
    def test_a_descendant_outside_the_group_cannot_hold_the_hook(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + 60
        pid_file = self.repo.parent / "escaped.pid"
        started = time.monotonic()
        code, _ = gate.run(f"setsid sh -c 'echo $$ > \"{pid_file}\"; exec sleep 30' & wait",
                           self.repo, gate.KILL_TIME + 1)
        try:
            self.assertEqual(code, 124)
            # The run budget, then at most a quarter of the kill reserve to read the pipe.
            self.assertLess(time.monotonic() - started, 1 + gate.KILL_TIME / 4 + 3)
        finally:
            if pid_file.exists():
                try:
                    os.kill(int(pid_file.read_text()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass

    def test_a_taskkill_timeout_still_kills_the_shell(self):
        gate = load_gate()
        process = mock.Mock(pid=4242)
        with mock.patch.object(gate.os, "name", "nt"), mock.patch.object(
                gate.subprocess, "run", side_effect=subprocess.TimeoutExpired("taskkill", 4)):
            gate.kill_tree(process)
        process.kill.assert_called_once()

    def test_the_kill_reserve_keeps_the_hook_inside_its_entry_timeout(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + gate.KILL_TIME + 0.5
        # Less than one second is left after the kill reserve: the command does not start.
        self.assertEqual(gate.run("echo never", self.repo, gate.remaining())[1], "no time left in the hook budget")
        self.assertLess(gate.BUDGET["check"] + 2, 300)

    def test_no_git_dir_means_no_state_files_in_the_tree(self):
        gate = load_gate()
        self.git("config", "ai.check", self.python("raise SystemExit(1)"))
        (self.repo / "a.txt").write_text("changed\n")
        real = gate.git
        gate.git = lambda root, *args, **kw: "" if args[:2] == ("rev-parse", "--absolute-git-dir") else real(root, *args, **kw)
        before = os.getcwd()
        os.chdir(self.repo)  # a relative state path would land here
        try:
            self.assertEqual(gate.check({"cwd": str(self.repo)}), 0)
        finally:
            os.chdir(before)
        self.assertEqual(sorted(p.name for p in self.repo.iterdir() if p.name.startswith("ai-gate")), [])

    def test_git_calls_and_the_check_share_one_budget(self):
        gate = load_gate()
        gate.deadline = time.monotonic() + 0.5
        self.assertEqual(gate.run("echo never", self.repo, gate.remaining() - 2)[0], 124)
        self.assertLessEqual(max(gate.BUDGET.values()), 290, "the Stop hook entry allows 300 s")

    def test_format_appends_the_edited_file_and_ignores_outside_paths(self):
        self.git("config", "ai.format", self.python("import sys; open(sys.argv[1], 'w').write('formatted')"))
        target = self.repo / "a.txt"
        self.assertEqual(self.gate("format", {"tool_input": {"file_path": str(target)}}).returncode, 0)
        self.assertEqual(target.read_text(), "formatted")
        outside = self.repo.parent / "outside.txt"
        outside.write_text("keep")
        self.gate("format", {"tool_input": {"file_path": str(outside)}})
        self.assertEqual(outside.read_text(), "keep")

    def test_suggest_reads_package_scripts(self):
        (self.repo / "package.json").write_text(json.dumps({"scripts": {"lint": "eslint .", "typecheck": "vue-tsc", "dev": "nuxt dev"}}))
        (self.repo / "pnpm-lock.yaml").write_text("")
        (self.repo / ".prettierrc").write_text("{}")
        result = subprocess.run([sys.executable, str(GATE), "suggest", str(self.repo)], capture_output=True, text=True)
        self.assertIn("pnpm lint && pnpm typecheck", result.stdout)
        self.assertIn("pnpm exec prettier --write --ignore-unknown", result.stdout)


class VerifyReminderTest(GateCase):
    """The Stop reminder reads the session transcript; it needs no ai.check."""

    def setUp(self):
        super().setUp()
        self.transcript = Path(self.tmp.name) / "session.jsonl"
        self.transcript.write_text("")
        temp = Path(self.tmp.name) / "temp"
        temp.mkdir()
        self.env = {"TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp)}

    def tool(self, name, **args):
        self.tool_count = getattr(self, "tool_count", 0) + 1
        message = {"role": "assistant", "content": [
            {"type": "tool_use", "id": f"toolu_{self.tool_count}", "name": name, "input": args}]}
        self.line({"type": "assistant", "message": message})
        return f"toolu_{self.tool_count}"

    def line(self, entry):
        with self.transcript.open("a") as lines:
            # Compact separators, as Claude Code writes its transcripts.
            lines.write((entry if isinstance(entry, str) else json.dumps(entry, separators=(",", ":"))) + "\n")

    def typed(self, text):
        self.line({"type": "user", "message": {"role": "user", "content": text}})

    def failed(self, tool_id):
        self.line({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": "denied", "is_error": True}]}})

    def stop(self, again=False):
        return self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s1",
                                   "stop_hook_active": again}, env=self.env)

    def test_an_unverified_edit_blocks_one_stop(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        first = self.stop()
        self.assertEqual(first.returncode, 2)
        self.assertIn("verification-before-completion", first.stderr)
        self.assertEqual(self.stop(again=True).returncode, 0)
        self.assertEqual(self.stop().returncode, 0)

    def test_a_new_edit_after_a_correction_blocks_again(self):
        self.tool("Write", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 2)
        self.typed("the logo is too big")
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 2)

    def test_verification_after_the_last_edit_lets_the_turn_end(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Skill", skill="verification-before-completion")
        self.assertEqual(self.stop().returncode, 0)
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.typed("<command-name>/verify</command-name>")
        self.assertEqual(self.stop().returncode, 0)

    def test_edits_outside_the_repository_are_ignored(self):
        self.tool("Write", file_path=str(Path(self.tmp.name) / "memory.md"))
        self.tool("Skill", skill="engineering-flow")
        self.assertEqual(self.stop().returncode, 0)

    def test_a_commit_message_draft_under_git_dir_is_not_an_edit(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Skill", skill="verification-before-completion")
        self.tool("Write", file_path=str(self.repo / ".git" / "COMMIT_DRAFT"))
        self.tool("Write", file_path=".git/COMMIT_DRAFT")
        self.tool("Write", file_path=str(self.repo / ".claude" / "COMMIT_DRAFT"))
        self.assertEqual(self.stop().returncode, 0)
        self.tool("Write", file_path=str(self.repo / ".github" / "ci.yml"))
        self.assertEqual(self.stop().returncode, 2)

    def test_the_claude_commit_message_draft_is_not_an_edit_in_a_linked_worktree(self):
        linked = self.repo.parent / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(linked))
        stop = lambda: self.gate("check", {"cwd": str(linked), "transcript_path": str(self.transcript),
                                           "session_id": "s1", "stop_hook_active": False}, env=self.env)
        self.tool("Edit", file_path=str(linked / "a.txt"))
        self.tool("Skill", skill="verification-before-completion")
        self.tool("Write", file_path=str(linked / ".claude" / "COMMIT_DRAFT"))
        self.tool("Write", file_path=str(linked / "pkg" / ".claude" / "COMMIT_DRAFT"))
        self.tool("Write", file_path=".claude/COMMIT_DRAFT")
        self.assertEqual(stop().returncode, 0)
        self.tool("Write", file_path=str(linked / ".claude" / "notes.md"))
        self.assertEqual(stop().returncode, 2)

    def test_the_repository_can_opt_out_with_any_git_false(self):
        self.git("config", "ai.remind", "no")
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 0)

    def test_a_failed_edit_is_not_a_change(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Skill", skill="verify")
        self.failed(self.tool("Edit", file_path=str(self.repo / "a.txt")))
        self.assertEqual(self.stop().returncode, 0)
        self.failed(self.tool("NotebookEdit", notebook_path=str(self.repo / "n.ipynb")))
        self.tool("NotebookEdit", notebook_path=str(self.repo / "n.ipynb"))
        self.assertEqual(self.stop().returncode, 2)

    def test_a_namespaced_verification_skill_counts(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Skill", skill="dotfiles-ai:verification-before-completion")
        self.assertEqual(self.stop().returncode, 0)

    def test_only_a_user_command_message_counts(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.line({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "type <command-name>/verify</command-name> next"}]}})
        self.assertEqual(self.stop().returncode, 2)

    def test_malformed_lines_do_not_break_the_reminder(self):
        self.line('{"type": "assistant", "message": "tool_use"}')
        self.line('{"message": {"content": [{"type": "tool_use", "name": "Edit", "input": "x"}]}}')
        self.line('{"truncated": "tool_use')
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Write", file_path="bad\u0000path")
        self.tool("Write", file_path=7)
        result = self.stop()
        self.assertEqual(result.returncode, 2, result.stderr)

    def commit(self, command, tool="Bash", cwd=None):
        return self.gate("commit", {"transcript_path": str(self.transcript), "session_id": "s1",
                                    "tool_name": tool, "tool_input": {"command": command},
                                    **({"cwd": str(cwd)} if cwd else {})}, env=self.env)

    def test_a_commit_of_unverified_edits_is_blocked_once(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        first = self.commit('git add a.txt && git commit -q -m "feat: x"')
        self.assertEqual(first.returncode, 2)
        self.assertIn("a commit is not a verification", first.stderr)
        self.assertEqual(self.commit('git commit -m "feat: x"').returncode, 0)
        # Once commit consumed the reminder for this edit, Stop must not re-block the same edit.
        self.assertEqual(self.stop().returncode, 0)
        # A subsequent edit still blocks Stop.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 2)

    def test_a_verified_commit_and_other_commands_pass(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.commit("git status && git log -1").returncode, 0)
        self.assertEqual(self.commit("git commit-tree HEAD^{tree}").returncode, 0)
        self.assertEqual(self.commit("git commit -m x", tool="Read").returncode, 0)
        self.tool("Skill", skill="verify")
        self.assertEqual(self.commit("git commit -m x").returncode, 0)

    def test_commit_with_dash_c_checks_that_repository(self):
        # The session starts in the parent folder, which is not a repository.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        command = '& git -C "project with spaces" --no-pager commit -m x'
        self.assertEqual(self.commit(command, tool="PowerShell", cwd=self.repo.parent).returncode, 2)

    def test_a_quoted_mention_does_not_spend_the_commit_reminder(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.commit('rg "git commit" docs/ && echo "then git commit"').returncode, 0)
        self.assertEqual(self.commit("git add . && git commit -m x").returncode, 2)

    def test_the_commit_pattern_scans_long_commands_quickly(self):
        start = time.monotonic()
        self.assertIsNone(load_gate().COMMIT.search('git -c a="' + "x " * 20000 + " status"))
        self.assertLess(time.monotonic() - start, 1)

    def test_the_stop_reminder_asks_for_a_review_line_and_proportionate_checks(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        message = self.stop().stderr
        self.assertIn("Review: small|medium|large", message)
        self.assertIn("Rerun only the checks that cover those edits", message)

    def test_a_check_that_still_fails_ends_the_turn_without_a_reminder(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        (self.repo / "a.txt").write_text("changed\n")
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 2)
        second = self.stop(again=True)
        self.assertEqual(second.returncode, 0)
        self.assertIn("still fails", second.stderr)
        self.assertNotIn("verification-before-completion", second.stderr)

    def test_a_failing_check_reports_before_the_reminder(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        (self.repo / "a.txt").write_text("changed\n")
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        first = self.stop()
        self.assertEqual(first.returncode, 2)
        self.assertIn("lint broke", first.stderr)
        self.assertNotIn("verification-before-completion", first.stderr)

    def passed(self, tool_id):
        self.line({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": "ok", "is_error": False}]}})

    def test_passing_ai_check_command_in_transcript_verifies_edits(self):
        self.git("config", "ai.check", "just check && git diff --check")
        stop_for_other_session = lambda: self.gate(
            "check", {"transcript_path": str(self.transcript), "session_id": "s2",
                      "stop_hook_active": False}, env=self.env)
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.failed(self.tool("Bash", command="just check && git diff --check"))
        self.assertEqual(self.commit("git commit -m x").returncode, 2)
        self.assertEqual(stop_for_other_session().returncode, 2)
        # A pending tool_use without a tool_result must not count as verified.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.tool("Bash", command="just check && git diff --check")
        self.assertEqual(self.commit("git commit -m x").returncode, 2)
        self.assertEqual(stop_for_other_session().returncode, 2)
        # A backgrounded command's immediate non-error launch result must not verify.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.passed(self.tool("Bash", command="just check && git diff --check", run_in_background=True))
        self.assertEqual(self.commit("git commit -m x").returncode, 2)
        self.assertEqual(stop_for_other_session().returncode, 2)
        # Non-exact command (extra internal spaces) must not match.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.passed(self.tool("Bash", command="just  check && git diff --check"))
        self.assertEqual(self.commit("git commit -m x").returncode, 2)
        self.assertEqual(stop_for_other_session().returncode, 2)
        # Exact match (outer whitespace trimmed) with non-error tool_result verifies.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.passed(self.tool("PowerShell", command=" just check && git diff --check "))
        self.assertEqual(self.commit("git commit -m y").returncode, 0)
        self.assertEqual(self.stop().returncode, 0)

    def test_clean_commit_after_edit_allows_stop_without_commit_marker(self):
        # Simulate a repo without ai.check where a clean commit happened after the last edit.
        other = self.repo.parent / "other_repo"
        other.mkdir()
        subprocess.run(["git", "-C", str(other), "init", "-q"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(other), "config", "user.email", "t@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(other), "config", "user.name", "t"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(other), "config", "commit.gpgsign", "false"], check=True, capture_output=True)
        (other / "b.txt").write_text("hi\n")

        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        # A failed git commit must not satisfy Stop.
        self.failed(self.tool("Bash", command="git commit -m fail"))
        self.assertEqual(self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s-fail"}, env=self.env).returncode, 2)

        # A commit targeting another repo via git -C must not satisfy Stop here.
        self.passed(self.tool("Bash", command=f'git -C "{other}" add b.txt && git -C "{other}" commit -qm other'))
        self.assertEqual(self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s-other"}, env=self.env).returncode, 2)

        # A successful commit with a dirty working tree must still block Stop.
        (self.repo / "a.txt").write_text("committed\n")
        self.git("add", "a.txt")
        self.git("commit", "-qm", "partial")
        (self.repo / "dirty.txt").write_text("untracked\n")
        self.passed(self.tool("Bash", command="git commit -qm partial"))
        self.assertEqual(self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s-dirty"}, env=self.env).returncode, 2)

        # Once the working tree is clean after a successful commit, Stop allows.
        (self.repo / "dirty.txt").unlink()
        self.assertEqual(self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s-clean"}, env=self.env).returncode, 0)

        # A new edit after that commit blocks Stop again.
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.gate("check", {"transcript_path": str(self.transcript), "session_id": "s-after"}, env=self.env).returncode, 2)

    def test_reminder_marker_persists_in_git_dir_across_temp_cleanup(self):
        self.tool("Edit", file_path=str(self.repo / "a.txt"))
        self.assertEqual(self.stop().returncode, 2)
        shutil.rmtree(self.env["TMPDIR"])
        Path(self.env["TMPDIR"]).mkdir()
        self.assertEqual(self.stop().returncode, 0)
        self.assertTrue((self.repo / ".git/ai-verify-reminder/s1.stop").is_file())
        gate = load_gate()
        self.assertEqual(gate.reminder_marker(self.repo, "../../evil", "stop").name, "_.._evil.stop")
        self.assertEqual(gate.reminder_marker(self.repo, "..", "commit").name, "session.commit")
        self.assertNotEqual(gate.reminder_marker(self.repo, "s1.commit", "stop"),
                            gate.reminder_marker(self.repo, "s1", "commit"))
        real_git = gate.git
        gate.git = lambda root, *args, **kw: "" if args[:2] == ("rev-parse", "--absolute-git-dir") else real_git(root, *args, **kw)
        self.assertEqual(gate.reminder_marker(self.repo, "s1", "stop"),
                         Path(tempfile.gettempdir()) / "ai-verify-reminder/s1.stop")


class AntigravityProjectGateTest(GateCase):
    def setUp(self):
        super().setUp()
        self.transcript = self.repo.parent / "transcript.jsonl"
        self.transcript.write_text("", encoding="utf-8")
        self.env = {"TMPDIR": self.tmp.name, "TMP": self.tmp.name, "TEMP": self.tmp.name}

    def planner_call(self, step_index, name, **args):
        self.planner_calls(step_index, [(name, args)])

    def planner_calls(self, step_index, calls):
        tool_calls = [{"name": name, "args": {k: json.dumps(v) for k, v in args.items()}}
                      for name, args in calls]
        entry = {"step_index": step_index, "type": "PLANNER_RESPONSE", "tool_calls": tool_calls}
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")

    def generic_step(self, step_index, status="DONE", error=None, exit_code=None, content=None):
        entry = {"step_index": step_index, "type": "GENERIC", "status": status}
        if error:
            entry["error"] = error
        if exit_code is not None:
            entry["exit_code"] = exit_code
        if content is not None:
            entry["content"] = content
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")

    def agy(self, mode, payload):
        result = self.gate(mode, {"conversationId": "conv-ag", "transcriptPath": str(self.transcript),
                                  **payload}, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_failed_edit_and_failed_verify_in_antigravity_transcript(self):
        # Single failed edit_file (step 1 -> GENERIC ERROR at step 2) must not trigger reminders.
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="ERROR", error="blocked by ai-guard")
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}}),
                         {"decision": "allow"})
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}),
                         {"decision": "stop"})

        # Multi-call step: call 0 (update_focus) succeeds at step 4; call 1 (edit_file) fails at step 5.
        self.planner_calls(3, [("update_focus", {"focus": "x"}), ("edit_file", {"Path": str(self.repo / "a.txt")})])
        self.generic_step(4, status="DONE")
        self.generic_step(5, status="ERROR", error="Target not found")
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}}),
                         {"decision": "allow"})

        # Multi-call step: call 0 (edit_file) succeeds at step 7; call 1 fails at step 8 -> triggers reminder.
        self.planner_calls(6, [("edit_file", {"Path": str(self.repo / "a.txt")}), ("read_file", {"Path": str(self.repo / "b.txt")})])
        self.generic_step(7, status="DONE")
        self.generic_step(8, status="ERROR", error="denied")
        # A failed read_file of verification-before-completion must not clear that edit.
        self.planner_call(9, "read_file", Path="/home/u/.gemini/config/skills/verification-before-completion/SKILL.md")
        self.generic_step(10, status="ERROR", error="missing")
        deny = self.agy("commit", {"hookEventName": "PreToolUse",
                                   "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}})
        self.assertEqual(deny["decision"], "deny")

    def test_session_start_advertises_local_git_gate_settings(self):
        self.assertEqual(self.agy("session-start", {"hookEventName": "SessionStart"}), {})
        self.git("config", "ai.check", "pnpm lint")
        self.git("config", "ai.format", "pnpm prettier --write")
        out = self.agy("session-start", {"hookEventName": "SessionStart"})
        msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("ai.check=pnpm lint", msg)
        self.assertIn("ai.format=pnpm prettier --write", msg)

    def test_format_commit_and_stop_follow_antigravity_protojson(self):
        marker = self.repo.parent / "formatted"
        self.git("config", "ai.format", self.python(f"import sys; open(r'{marker}', 'w').write(sys.argv[1])"))
        out = self.agy("format", {"hookEventName": "PostToolUse",
                                  "toolCall": {"name": "edit_file", "args": {"Path": str(self.repo / "a.txt")}}})
        self.assertEqual(out, {})
        self.assertEqual(Path(marker.read_text()).resolve(), (self.repo / "a.txt").resolve())

        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        commit_deny = self.agy("commit", {"hookEventName": "PreToolUse",
                                          "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}})
        self.assertEqual(commit_deny["decision"], "deny")
        self.assertIn("a commit is not a verification", commit_deny["reason"])
        # Second commit with same unverified edit passes (one-shot reminder).
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}}),
                         {"decision": "allow"})
        # Stop must not re-block the same edit already reminded by commit.
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}),
                         {"decision": "stop"})

        # A new edit plus mentioning /verify mid-sentence in USER_INPUT must still trigger Stop.
        self.planner_call(2, "edit_file", Path=str(self.repo / "a.txt"))
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "USER_INPUT", "content": "please do not skip /verify"}) + "\n")
        stop_cont = self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                       "continuationActive": False})
        self.assertEqual(stop_cont["decision"], "continue")
        self.assertIn("verification-before-completion", stop_cont["reason"])

        # Reading the verification skill satisfies the reminder for subsequent edits/commits.
        self.planner_call(3, "edit_file", Path=str(self.repo / "a.txt"))
        self.planner_call(4, "read_file", Path="/home/u/.gemini/config/skills/verification-before-completion/SKILL.md")
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m y"}}}),
                         {"decision": "allow"})
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}),
                         {"decision": "stop"})

    def test_stop_respects_user_cancel_and_ai_check_continuation(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}), {"decision": "stop"})
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "USER_CANCELED",
                                            "continuationActive": False}), {"decision": "stop"})
        first = self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                   "continuationActive": False})
        self.assertEqual(first["decision"], "continue")
        self.assertIn("lint broke", first["reason"])
        second = self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                    "continuationActive": True})
        self.assertEqual(second, {"decision": "stop"})

    def test_antigravity_ai_check_run_command_verifies_only_when_exit_zero(self):
        self.git("config", "ai.check", "just check && git diff --check")
        stop_other = lambda: self.agy("check", {"conversationId": "conv-ag-stop", "hookEventName": "Stop",
                                                "terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="DONE")
        # Non-zero exit_code even with nested "exit_code":0 in content must not verify.
        self.planner_call(3, "run_command", CommandLine="just check && git diff --check")
        self.generic_step(4, status="DONE", exit_code=1, content='log: "exit_code":0')
        # Backgrounded / running command without exit_code must not verify.
        self.planner_call(5, "run_command", CommandLine="just check && git diff --check")
        self.generic_step(6, status="DONE")
        # Boolean exit_code=False must not verify.
        self.planner_call(7, "run_command", CommandLine="just check && git diff --check")
        self.generic_step(8, status="DONE", exit_code=False)
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m x"}}})["decision"],
                         "deny")
        self.assertEqual(stop_other()["decision"], "continue")

        self.planner_call(9, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(10, status="DONE")
        self.planner_call(11, "run_command", CommandLine="just check && git diff --check")
        self.generic_step(12, status="DONE", exit_code=0)
        self.assertEqual(self.agy("commit", {"hookEventName": "PreToolUse",
                                             "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m y"}}}),
                         {"decision": "allow"})
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}),
                         {"decision": "stop"})

    def system_msg(self, sender, content, step_index=None):
        entry = {
            "type": "SYSTEM_MESSAGE",
            "status": "DONE",
            "content": (
                f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-25T12:00:00Z "
                f"sender={sender} priority=MESSAGE_PRIORITY_HIGH content={content}\n</SYSTEM_MESSAGE>"
            ),
        }
        if step_index is not None:
            entry["step_index"] = step_index
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")

    def user_input(self, content):
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "USER_INPUT", "content": content}) + "\n")

    def stop_check(self, conv="conv-ag"):
        return self.agy("check", {"conversationId": conv, "hookEventName": "Stop",
                                  "terminationReason": "NO_TOOL_CALL", "continuationActive": False})

    def test_antigravity_background_commit_result_controls_stop(self):
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="DONE")
        self.planner_call(3, "run_command", CommandLine="git commit -m bg-fail")
        self.generic_step(4, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-4")
        # While the background commit runs, Stop yields without spending the marker.
        self.assertEqual(self.stop_check(), {"decision": "stop"})
        self.assertFalse((self.repo / ".git/ai-verify-reminder/conv-ag.stop").exists())

        # A failing background commit must still block Stop even if stdout quotes exit code 0.
        self.system_msg("conv-ag/task-4",
                        'Task id "conv-ag/task-4" finished with result:\nCommand exited with code 1.\n'
                        'Command output:\nCommand exited with code 0.')
        self.assertEqual(self.stop_check("conv-bg-fail")["decision"], "continue")

        # A succeeding background commit with a clean tree allows Stop.
        self.planner_call(5, "run_command", CommandLine="git commit -m bg-ok")
        self.generic_step(6, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-6")
        self.assertEqual(self.stop_check("conv-bg-ok"), {"decision": "stop"})
        self.system_msg("conv-ag/task-6",
                        'Task id "conv-ag/task-6" finished with result:\nCommand exited with code 0.')
        self.assertEqual(self.stop_check("conv-bg-ok"), {"decision": "stop"})

        # A foreground Antigravity commit with a clean tree allows Stop; dirty tree still blocks.
        self.planner_call(7, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(8, status="DONE")
        self.planner_call(9, "run_command", CommandLine="git commit -m fg-ok")
        self.generic_step(10, status="DONE", exit_code=0)
        self.assertEqual(self.stop_check("conv-fg-ok"), {"decision": "stop"})
        (self.repo / "dirty.txt").write_text("untracked\n")
        self.assertEqual(self.stop_check("conv-fg-dirty")["decision"], "continue")
        (self.repo / "dirty.txt").unlink()

    def test_antigravity_background_task_lifecycle_and_daemon(self):
        self.git("config", "ai.check", self.python("import sys; print('lint broke'); sys.exit(3)"))
        (self.repo / "a.txt").write_text("changed\n")
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="DONE")
        # A read_file containing literal task/subagent strings must not suppress Stop.
        self.planner_call(3, "read_file", Path=str(self.repo / "a.txt"))
        self.generic_step(
            4, status="DONE",
            content='Tool is running as a background task with task id: fake/task-9\n"conversationId": "fake-sub"'
        )
        self.assertEqual(self.stop_check("conv-literal")["decision"], "continue")

        # A backgrounded non-daemon run_command suppresses Stop even when ai.check fails.
        self.planner_call(5, "run_command", CommandLine="./gradlew check")
        self.generic_step(6, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-6")
        self.assertEqual(self.stop_check("conv-task"), {"decision": "stop"})
        self.assertFalse((self.repo / ".git/ai-verify-reminder/conv-task.stop").exists())

        # Progress notification keeps the task pending.
        self.system_msg("conv-ag/task-6", "Background command is still running after 60s: ./gradlew check")
        self.assertEqual(self.stop_check("conv-task"), {"decision": "stop"})

        # manage_task(status) reporting RUNNING keeps it pending; DONE clears it.
        self.planner_call(7, "manage_task", Action="status", TaskId="conv-ag/task-6")
        self.generic_step(8, status="DONE", content="Task: conv-ag/task-6\nStatus: RUNNING\n")
        self.assertEqual(self.stop_check("conv-task"), {"decision": "stop"})
        self.planner_call(9, "manage_task", Action="status", TaskId="conv-ag/task-6")
        self.generic_step(10, status="DONE", content="Task: conv-ag/task-6\nStatus: DONE\n")
        self.assertEqual(self.stop_check("conv-task-done")["decision"], "continue")

        # Killing a running task clears the wait.
        self.planner_call(11, "schedule", DurationSeconds=30, Prompt="ping")
        self.generic_step(12, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-12")
        self.assertEqual(self.stop_check("conv-kill"), {"decision": "stop"})
        self.planner_call(13, "manage_task", Action="kill", TaskId="conv-ag/task-12")
        self.generic_step(14, status="DONE", content="Killed task conv-ag/task-12")
        self.assertEqual(self.stop_check("conv-kill")["decision"], "continue")

        # Completion SYSTEM_MESSAGE clears a running task even when stdout mentions "is still running".
        self.planner_call(15, "run_command", CommandLine="sleep 5")
        self.generic_step(16, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-16")
        self.assertEqual(self.stop_check("conv-finish"), {"decision": "stop"})
        self.system_msg("conv-ag/task-16",
                        'Task id "conv-ag/task-16" finished with result:\nCommand exited with code 0.\n'
                        'Command output:\nserver is still running')
        self.assertEqual(self.stop_check("conv-finish")["decision"], "continue")

        # Fallback step-{step} task (no task id in RUNNING message) clears on subsequent DONE.
        self.planner_call(17, "run_command", CommandLine="sleep 3")
        self.generic_step(18, status="RUNNING", content="running...")
        self.assertEqual(self.stop_check("conv-step-fallback"), {"decision": "stop"})
        self.generic_step(18, status="DONE", exit_code=0, content="done")
        self.assertEqual(self.stop_check("conv-step-fallback")["decision"], "continue")

        # manage_task(list) reporting no running tasks clears pending_tasks.
        self.planner_call(19, "run_command", CommandLine="sleep 5")
        self.generic_step(20, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-20")
        self.assertEqual(self.stop_check("conv-list"), {"decision": "stop"})
        self.planner_call(21, "manage_task", Action="list")
        self.generic_step(22, status="DONE", content="No background tasks running.")
        self.assertEqual(self.stop_check("conv-list")["decision"], "continue")

        # IsDaemon=True must not suppress Stop.
        self.planner_call(23, "run_command", CommandLine="npm run dev", IsDaemon=True)
        self.generic_step(24, status="RUNNING",
                          content="Tool is running as a background task with task id: conv-ag/task-24")
        self.assertEqual(self.stop_check("conv-daemon")["decision"], "continue")

    def test_antigravity_subagent_lifecycle_and_user_turn_reset(self):
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="DONE")
        self.planner_call(3, "invoke_subagent", TypeName="research", Role="Reviewer", Prompt="review")
        self.generic_step(4, status="DONE",
                          content='Created the following subagent:\n{"conversationId": "sub-1"}')
        self.assertEqual(self.stop_check("conv-sub"), {"decision": "stop"})
        self.assertFalse((self.repo / ".git/ai-verify-reminder/conv-sub.stop").exists())

        # Reply from sub-1 clears the wait.
        self.system_msg("sub-1", "Review done")
        self.assertEqual(self.stop_check("conv-sub-1")["decision"], "continue")

        # send_message to known sub-1 re-arms the wait; unknown recipient does not.
        self.planner_call(5, "send_message", Recipient="sub-1", Message="follow up")
        self.generic_step(6, status="DONE", content="Sent")
        self.assertEqual(self.stop_check("conv-sub-2"), {"decision": "stop"})
        self.planner_call(7, "manage_subagents", Action="kill", ConversationIds=["sub-1"])
        self.generic_step(8, status="DONE", content="Killed")
        self.assertEqual(self.stop_check("conv-sub-2")["decision"], "continue")

        self.planner_call(9, "send_message", Recipient="parent-unknown", Message="reply")
        self.generic_step(10, status="DONE", content="Sent")
        self.assertEqual(self.stop_check("conv-sub-unknown")["decision"], "continue")

        # kill_all clears multiple pending subagents; new USER_INPUT clears orphaned waits.
        self.planner_call(11, "invoke_subagent", TypeName="research", Role="Reviewer B", Prompt="review")
        self.generic_step(12, status="DONE",
                          content='Created the following subagent:\n{"conversationId": "sub-2"}')
        self.assertEqual(self.stop_check("conv-sub-3"), {"decision": "stop"})
        self.planner_call(13, "manage_subagents", Action="kill_all")
        self.generic_step(14, status="DONE", content="Killed all")
        self.assertEqual(self.stop_check("conv-sub-3")["decision"], "continue")

        self.planner_call(15, "invoke_subagent", TypeName="research", Role="Reviewer C", Prompt="review")
        self.generic_step(16, status="DONE",
                          content='Created the following subagent:\n{"conversationId": "sub-3"}')
        self.assertEqual(self.stop_check("conv-sub-4"), {"decision": "stop"})
        self.user_input("continue please")
        self.assertEqual(self.stop_check("conv-sub-4")["decision"], "continue")

    def test_antigravity_reminder_marker_survives_tmp_wipe(self):
        self.planner_call(1, "edit_file", Path=str(self.repo / "a.txt"))
        self.generic_step(2, status="DONE")
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False})["decision"],
                         "continue")
        temp_marker_dir = Path(self.env["TMPDIR"]) / "ai-verify-reminder"
        if temp_marker_dir.exists():
            shutil.rmtree(temp_marker_dir)
        self.assertEqual(self.agy("check", {"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL",
                                            "continuationActive": False}),
                         {"decision": "stop"})
        self.assertTrue((self.repo / ".git/ai-verify-reminder/conv-ag.stop").is_file())


if __name__ == "__main__":
    unittest.main()
