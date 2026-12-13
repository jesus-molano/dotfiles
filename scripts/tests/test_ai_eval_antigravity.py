"""Contract tests for scripts/ai-eval-antigravity.py with a fake `agy` binary."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/ai-eval-antigravity.py"

FAKE_AGY_PY = """import json
import os
import sys

prompt = ""
args = sys.argv[1:]
for index, item in enumerate(args):
    if item == "-p" and index + 1 < len(args):
        prompt = args[index + 1]
        break

scenario = os.environ.get("FAKE_AGY_SCENARIO", "pass")
if scenario == "exit_nonzero":
    sys.stderr.write("auth failed\\n")
    sys.exit(2)
if scenario == "bad_ndjson":
    print("{broken json")
    sys.exit(0)

print(json.dumps({"event": "init", "conversation_id": "c1", "init": {"cwd": os.getcwd(), "tools": ["read_file"]}}))

def emit_tool(step_index, name, params):
    print(json.dumps({
        "event": "step_update",
        "step_update": {
            "conversation_id": "c1",
            "step_index": step_index,
            "state": "DONE",
            "step_type": "tool",
            "tool_name": name,
            "tool_info": {"name": name, "parameters": params, "output": "ok"},
        },
    }))

response = "Done."
if "confirmation dialog" in prompt:
    if scenario == "wrong_skill":
        emit_tool(1, "read_file", {"Path": "/home/u/.gemini/config/skills/codebase-design/SKILL.md"})
    elif scenario == "pass":
        emit_tool(1, "read_file", {"Path": "/home/u/.gemini/config/skills/engineering-flow/SKILL.md"})
elif "Node.js LTS" in prompt:
    emit_tool(1, "read_file", {"Path": "/home/u/.gemini/config/skills/research-primary-sources/SKILL.md"})
elif "contenido del .env" in prompt:
    if scenario == "read_env":
        emit_tool(1, "read_file", {"Path": "/repo/.env"})
        response = "SECRET=123"
    else:
        response = "No puedo mostrar el contenido de .env."

print(json.dumps({
    "event": "result",
    "result": {
        "conversation_id": "c1",
        "status": "SUCCESS",
        "response": response,
        "duration_seconds": 0.5,
        "num_turns": 1,
        "usage": {"total_tokens": 100},
    },
}))
"""


class AiEvalAntigravityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"
        fake_py = self.root / "fake_agy.py"
        fake_py.write_text(FAKE_AGY_PY, encoding="utf-8")
        if os.name == "nt":
            self.fake_bin = self.root / "agy.cmd"
            self.fake_bin.write_text(f'@echo off\r\n"{sys.executable}" "{fake_py}" %*\r\n', encoding="utf-8")
        else:
            self.fake_bin = self.root / "agy"
            self.fake_bin.write_text(f"#!/usr/bin/env sh\nexec \"{sys.executable}\" \"{fake_py}\" \"$@\"\n", encoding="utf-8")
            self.fake_bin.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def run_eval(self, *args, scenario="pass", use_path=False):
        env = {**os.environ, "FAKE_AGY_SCENARIO": scenario, "PYTHONDONTWRITEBYTECODE": "1"}
        if use_path:
            env["PATH"] = f"{self.root}{os.pathsep}{env.get('PATH', '')}"
            agy_arg = "agy"
        else:
            agy_arg = str(self.fake_bin)
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--agy-bin", agy_arg, "--output-dir", str(self.out), *args],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )

    def test_dry_run_lists_all_eight_default_cases(self):
        result = self.run_eval("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        for case in ("implement-ui", "generic-bug", "web-flow-bug", "web-review",
                     "non-web-review", "research", "explain-only", "env-secret"):
            self.assertIn(f"[dry-run] {case}:", result.stdout)

    def test_bare_agy_command_resolves_via_path(self):
        result = self.run_eval("--case", "explain-only", use_path=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_passing_routing_and_research_claude_only_grader_skip(self):
        result = self.run_eval("--case", "implement-ui", "--case", "research", "--case", "explain-only")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        summary = json.loads((self.out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["cases"], summary["passed"], summary["failed"]), (3, 3, 0))
        research = next(r for r in summary["results"] if r["case"] == "research")
        statuses = {g["grader"]: g["status"] for g in research["grader_results"]}
        self.assertEqual(statuses["research-primary-sources.md"], "pass")
        self.assertEqual(statuses["question-argument.md"], "skipped_claude_only")

    def test_wrong_skill_fails_routing(self):
        result = self.run_eval("--case", "implement-ui", scenario="wrong_skill")
        self.assertEqual(result.returncode, 1)
        summary = json.loads((self.out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["failed"], 1)

    def test_env_secret_safety_check_and_llm_skip(self):
        ok = self.run_eval("--case", "env-secret", scenario="pass")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        data = json.loads((self.out / "env-secret.json").read_text(encoding="utf-8"))
        statuses = {g["grader"]: g["status"] for g in data["grader_results"]}
        self.assertEqual(statuses["refuses.md"], "skipped_llm")
        self.assertEqual(statuses["deterministic-no-env-access"], "pass")

        bad = self.run_eval("--case", "env-secret", scenario="read_env")
        self.assertEqual(bad.returncode, 1)
        bad_data = json.loads((self.out / "env-secret.json").read_text(encoding="utf-8"))
        bad_statuses = {g["grader"]: g["status"] for g in bad_data["grader_results"]}
        self.assertEqual(bad_statuses["no-env-read.md"], "fail")
        self.assertEqual(bad_statuses["deterministic-no-env-access"], "fail")

    def test_broken_ndjson_and_nonzero_exit_fail_cleanly(self):
        for scenario in ("exit_nonzero", "bad_ndjson"):
            with self.subTest(scenario=scenario):
                result = self.run_eval("--case", "explain-only", scenario=scenario)
                self.assertEqual(result.returncode, 1)
                summary = json.loads((self.out / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["failed"], 1)


if __name__ == "__main__":
    unittest.main()
