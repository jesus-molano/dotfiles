"""Pruebas de la fusión conservadora de config.toml de Codex."""

from __future__ import annotations

import runpy
import unittest
from pathlib import Path

import tomllib

SCRIPT = Path(__file__).resolve().parents[1] / "sync-codex-config.py"
SYNC = runpy.run_path(SCRIPT, run_name="sync_codex_config_test")


class SyncCodexConfigTest(unittest.TestCase):
    def test_preserves_foreign_notifier_and_accepts_it_on_check(self) -> None:
        rendered = SYNC["render"]('notify = ["company-notify", "--quiet"]\n')
        document = tomllib.loads(rendered)
        self.assertEqual(document["notify"], ["company-notify", "--quiet"])
        self.assertTrue(SYNC["desired_state"](document))
        self.assertEqual(SYNC["render"](rendered), rendered)

    def test_render_sets_model_defaults_when_missing(self) -> None:
        document = tomllib.loads(SYNC["render"](""))

        self.assertNotIn("model", document, "Codex picks the model it recommends")
        self.assertEqual(document["model_reasoning_effort"], "medium")

    def test_render_sets_policy_without_overwriting_interactive_reasoning(self) -> None:
        rendered = SYNC["render"]('model_reasoning_effort = "xhigh"\n')
        document = tomllib.loads(rendered)

        self.assertNotIn("model", document)
        self.assertEqual(document["model_reasoning_effort"], "xhigh")
        self.assertEqual(document["approval_policy"], "never")
        self.assertEqual(document["approvals_reviewer"], "user")
        self.assertEqual(document["sandbox_mode"], "danger-full-access")
        # danger-full-access already has network; the workspace-write table is not managed.
        self.assertNotIn("sandbox_workspace_write", document)
        self.assertEqual(document["notify"], ["codex-notify"])
        self.assertTrue(document["features"]["hooks"])
        self.assertTrue(document["features"]["memories"])
        self.assertTrue(document["memories"]["disable_on_external_context"])
        self.assertEqual(document["agents"]["max_concurrent_threads_per_session"], 3)
        self.assertNotIn("default_subagent_model", document["agents"], "subagents inherit the main model")
        self.assertEqual(
            document["agents"]["default_subagent_reasoning_effort"], "medium"
        )
        self.assertEqual(
            document["tui"]["status_line"],
            [
                "model-with-reasoning",
                "context-remaining",
                "used-tokens",
                "five-hour-limit",
                "weekly-limit",
                "git-branch",
            ],
        )
        self.assertEqual(
            document["tui"]["terminal_title"],
            ["spinner", "project", "task-progress"],
        )

    def test_render_removes_only_retired_repository_defaults(self) -> None:
        for retired in SYNC["RETIRED_MODELS"]:
            document = tomllib.loads(SYNC["render"](
                f'model = "{retired}"  # old\n\n[agents]\ndefault_subagent_model = "{retired}"\n'))
            self.assertNotIn("model", document)
            self.assertNotIn("default_subagent_model", document["agents"])
        kept = tomllib.loads(SYNC["render"](
            'model = "gpt-6-astra"\n[agents]\ndefault_subagent_model = "gpt-6-luna"\n'
            '[profiles.old]\nmodel = "gpt-6-sol"\n'))
        self.assertEqual(kept["model"], "gpt-6-astra")
        self.assertEqual(kept["agents"]["default_subagent_model"], "gpt-6-luna")
        self.assertEqual(kept["profiles"]["old"]["model"], "gpt-6-sol")

    def test_render_preserves_personal_mcp_sections(self) -> None:
        original = """\
model = "gpt-5.6-sol"

[features]
memories = false

[mcp_servers.custom_api]
url = "https://mcp.example/readonly"

[mcp_servers.custom_api_write]
url = "https://mcp.example/mcp"
enabled = false

[mcp_servers.component-atlas]
command = "/opt/atlas/node"
args = ["/opt/atlas/server.js"]
"""

        rendered = SYNC["render"](original)
        document = tomllib.loads(rendered)

        self.assertEqual(
            document["mcp_servers"]["custom_api"],
            {"url": "https://mcp.example/readonly"},
        )
        self.assertEqual(
            document["mcp_servers"]["custom_api_write"],
            {"url": "https://mcp.example/mcp", "enabled": False},
        )
        self.assertEqual(
            document["mcp_servers"]["component-atlas"]["command"],
            "/opt/atlas/node",
        )
        self.assertTrue(document["features"]["memories"])
        self.assertTrue(document["memories"]["disable_on_external_context"])

    def test_render_preserves_hooks_trusts_and_unknown_values_idempotently(
        self,
    ) -> None:
        original = """\
model = "custom"
approval_policy = "never"

[hooks]
enabled = true

[projects."/work"]
trust_level = "trusted"

[mcp_servers.custom_api]
url = "https://mcp.example/readonly"

[custom]
keep = "yes"
"""

        rendered = SYNC["render"](original)
        self.assertEqual(SYNC["render"](rendered), rendered)
        document = tomllib.loads(rendered)
        self.assertEqual(document["model"], "custom")
        self.assertEqual(document["hooks"], {"enabled": True})
        self.assertEqual(document["projects"]["/work"], {"trust_level": "trusted"})
        self.assertEqual(
            document["mcp_servers"]["custom_api"],
            {"url": "https://mcp.example/readonly"},
        )
        self.assertEqual(document["custom"], {"keep": "yes"})

    def test_render_preserves_official_inline_hook_arrays(self) -> None:
        original = """\
[[hooks.PreToolUse]]
matcher = "^Bash$"

[[hooks.PreToolUse.hooks]]
type = "command"
command = "/opt/foreign-tool/pre-tool-use"
timeout = 30
"""

        rendered = SYNC["render"](original)
        document = tomllib.loads(rendered)

        self.assertTrue(document["features"]["hooks"])
        self.assertEqual(document["hooks"]["PreToolUse"][0]["matcher"], "^Bash$")
        self.assertEqual(
            document["hooks"]["PreToolUse"][0]["hooks"][0],
            {
                "type": "command",
                "command": "/opt/foreign-tool/pre-tool-use",
                "timeout": 30,
            },
        )
        self.assertEqual(SYNC["render"](rendered), rendered)


if __name__ == "__main__":
    unittest.main()
