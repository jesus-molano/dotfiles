"""Portable deployment contracts; Windows tests use copies even on Linux."""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("ai_sync", SCRIPTS / "sync-ai.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class AISyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ai sync spaces ")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "User With Spaces"
        self.home.mkdir()

    def build(self, platform="windows", clients="both"):
        obj = sync.Sync(self.home, platform, clients)
        obj.plan()
        return obj

    def json_write(self, name, data):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_preview_writes_nothing(self):
        self.assertGreater(len(self.build().operations), 20)
        self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "Linux skill link contract")
    def test_link_replacement_failure_preserves_previous_target(self):
        path = self.home / "skill"
        path.symlink_to(self.home / "previous", target_is_directory=True)
        before = sync.snapshot(path)
        with patch.object(sync.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                sync.restore(path, {"kind": "link", "target": str(self.home / "next")})
        self.assertEqual(sync.snapshot(path), before)
        self.assertEqual(list(self.home.iterdir()), [path])

    def test_clean_windows_copies_and_second_apply(self):
        self.build().apply()
        self.assertFalse(any(p.is_symlink() for p in self.home.rglob("*")))
        self.assertFalse((self.home / ".claude/skills/cachyos-host-audit").exists())
        self.assertTrue((self.home / ".claude/agents/reviewer-linux.md").exists())
        settings = sync.read_json(self.home / ".claude/settings.json")
        # Windows has no desktop notifier; the only Stop entry is the project gate.
        self.assertEqual([g["hooks"][0]["command"].split()[-1] for g in settings["hooks"]["Stop"]], ["check"])
        self.assertTrue(settings["hooks"]["PostToolUse"][0]["hooks"][0]["command"].endswith("project-gate.py\" format"))
        # The guard first, then the project gate's pre-commit verification reminder.
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 2)
        commit = settings["hooks"]["PreToolUse"][1]
        self.assertEqual(commit["matcher"], "^(Bash|PowerShell)$")
        self.assertTrue(commit["hooks"][0]["command"].endswith("project-gate.py\" commit"))
        self.assertTrue((self.home / ".claude/hooks/ai-guard.py").is_file())
        self.assertIn("Read(**/.env)", settings["permissions"]["deny"])
        self.assertIn("Read(~/.codex/auth.json)", settings["permissions"]["deny"])
        self.assertIn("Read(~/.t3/userdata/secrets/*.bin)", settings["permissions"]["deny"])
        self.assertIn("Read(~/.t3/userdata/clerk/**)", settings["permissions"]["deny"])
        self.assertIn("Read(~/.t3/service.env)", settings["permissions"]["deny"])
        self.assertIn("Edit(~/.t3/service.env)", settings["permissions"]["deny"])
        self.assertNotIn("Read(~/.t3/userdata/secrets/**)", settings["permissions"]["deny"])
        self.assertEqual(settings["autoMode"]["soft_deny"][0], "$defaults")
        self.assertEqual(len(settings["autoMode"]["soft_deny"]), len(sync.AUTO_SOFT_DENY))
        self.assertTrue(settings["statusLine"]["command"].startswith(f'"{Path(sys.executable).as_posix()}" '))
        matcher = re.compile(settings["hooks"]["PreToolUse"][0]["matcher"])
        for tool in ("Bash", "PowerShell", "Monitor", "Workflow", "Read", "Grep", "Write", "Edit", "MultiEdit", "CronCreate",
                     "ScheduleWakeup", "RemoteTrigger", "SendMessage", "mcp__github__search_code"):
            self.assertTrue(matcher.search(tool), tool)
        for tool in ("NotebookEdit", "EditFile", "xmcp__a__b"):
            self.assertFalse(matcher.search(tool), f"anchored matcher must skip {tool}")
        self.assertIn("Edit(~/.local/state/dotfiles/ai/workflow-grants/**)", settings["permissions"]["deny"])
        deny = settings["permissions"]["deny"]
        # A gitignore negation carves out only the path rules listed before it.
        self.assertLess(deny.index("Read(**/.env.*)"), deny.index("Read(!.env.example)"))
        self.assertLess(deny.index("Edit(**/.env.*)"), deny.index("Edit(!.env.example)"))
        self.assertIn("Creating, changing or deleting workflow opt-in markers", settings["autoMode"]["soft_deny"])
        self.assertNotIn("sandbox", settings, "native Windows has no Claude Code sandbox")
        # The guard also records the user's workflow opt-in; it has no matcher on UserPromptSubmit.
        guard = settings["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual(settings["hooks"]["UserPromptSubmit"], [{"hooks": guard}])
        self.assertEqual(settings["hooks"]["UserPromptExpansion"], [{"matcher": "workflow-authoring", "hooks": guard}])
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["permissions"]["defaultMode"], "auto")
        self.assertEqual(settings["permissions"]["disableBypassPermissionsMode"], "disable")
        self.assertEqual(self.build().operations, [])
        self.assertIsNone(self.build().apply())

    def test_windows_skill_exports_exclude_generated_python_cache(self):
        source = Path(self.tmp.name) / "Source With Spaces"
        shutil.copytree(sync.ROOT / "ai", source / "ai")
        shutil.copytree(sync.ROOT / "scripts", source / "scripts")
        skill = source / "ai/skills/engineering-flow"
        cache = skill / "scripts/__pycache__"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "generated.pyc").write_bytes(b"generated")
        (skill / "scripts/legacy.pyc").write_bytes(b"legacy")
        (skill / "scripts/legacy.pyo").write_bytes(b"optimized")
        first = sync.Sync(self.home, "windows", "both", root=source)
        first.plan()
        first.apply()
        for client in (".claude", ".agents"):
            deployed = self.home / client / "skills/engineering-flow"
            self.assertTrue((deployed / "SKILL.md").is_file())
            self.assertFalse(list(deployed.rglob("__pycache__")))
            self.assertFalse(list(deployed.rglob("*.pyc")))
            self.assertFalse(list(deployed.rglob("*.pyo")))
        (cache / "generated.pyc").write_bytes(b"regenerated")
        self.assertEqual(sync.Sync(self.home, "windows", "both", root=source).plan(), [])
        # Full snapshots retain cache data when used for backup/rollback.
        self.assertIn("__pycache__", sync.snapshot(skill / "scripts")["entries"])

    def test_keep_models_connections_corporate_preferences_and_hooks(self):
        self.json_write(".claude/settings.json", {"model": "local-choice", "effortLevel": "medium",
            "company": {"keep": True}, "hooks": {"Stop": [{"matcher": "corp", "hooks": []}]}})
        self.json_write(".claude.json", {"oauthAccount": {"private": "fixture"},
            "mcpServers": {"company": {"type": "http", "url": "https://example.com"}},
            "projects": {"C:/Work Space": {"allowedTools": []}}})
        self.build().apply()
        settings = sync.read_json(self.home / ".claude/settings.json")
        self.assertEqual(settings["model"], "local-choice")
        self.assertEqual(settings["effortLevel"], "medium")
        self.assertTrue(settings["company"]["keep"])
        self.assertEqual(settings["hooks"]["Stop"][0]["matcher"], "corp")
        private = sync.read_json(self.home / ".claude.json")
        self.assertEqual(private["oauthAccount"]["private"], "fixture")
        self.assertIn("company", private["mcpServers"])
        self.assertIn("C:/Work Space", private["projects"])

    def test_unmanaged_edit_after_sync_is_preserved(self):
        self.build().apply()
        path = self.home / ".claude/settings.json"
        data = sync.read_json(path)
        data["model"] = "later-choice"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.build().operations, [])

    def test_managed_key_edit_conflicts(self):
        self.build().apply()
        path = self.home / ".claude/settings.json"
        data = sync.read_json(path)
        data["language"] = "french"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "managed key modified"):
            self.build()

    def test_modified_role_conflicts(self):
        self.build().apply()
        path = self.home / ".claude/agents/reviewer-web.md"
        path.write_text("foreign", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "managed file modified"):
            self.build()

    def test_foreign_skill_conflicts_without_overwrite(self):
        path = self.home / ".claude/skills/clarify-change/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("personal", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "foreign target"):
            self.build()
        self.assertEqual(path.read_text(), "personal")

    def test_exact_rollback_restores_original_config(self):
        self.json_write(".claude/settings.json", {"theme": "existing"})
        original = (self.home / ".claude/settings.json").read_bytes()
        obj = self.build()
        backup = obj.apply()
        obj.rollback(backup)
        self.assertEqual((self.home / ".claude/settings.json").read_bytes(), original)
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        self.assertFalse(obj.state_path.exists())
        with self.assertRaisesRegex(ValueError, "already restored"):
            obj.rollback(backup)
        # Per-file rollback retains empty folders; a fresh deployment can adopt
        # these without treating them as foreign user content.
        self.build().apply()
        self.assertEqual(self.build().operations, [])

    def test_rollback_refuses_any_later_edit(self):
        obj = self.build()
        backup = obj.apply()
        path = self.home / ".claude/settings.json"
        path.write_text(path.read_text() + " ", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "later change"):
            obj.rollback(backup)
        self.assertTrue((self.home / ".claude/CLAUDE.md").exists())

    def test_toctou_stops_before_write(self):
        obj = self.build()
        self.json_write(".claude/settings.json", {"company": True})
        with self.assertRaisesRegex(ValueError, "Concurrent change"):
            obj.apply()
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())

    def test_failed_apply_rolls_back_completed_operations(self):
        obj = self.build()
        real = sync.restore
        count = 0
        def failing(path, value):
            nonlocal count
            count += 1
            if count == 3:
                raise OSError("fixture failure")
            return real(path, value)
        with patch.object(sync, "restore", side_effect=failing):
            with self.assertRaises(OSError):
                obj.apply()
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        self.assertFalse(obj.state_path.exists())

    def test_codex_model_and_unrelated_tables_preserved_atlas_removed(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir()
        path.write_text('model = "chosen"\nmodel_reasoning_effort = "xhigh"\n'
                        '[mcp_servers.component-atlas]\ncommand = "old"\n'
                        '[hooks]\ncustom = true\n', encoding="utf-8")
        self.build().apply()
        data = sync.tomllib.loads(path.read_text())
        self.assertEqual(data["model"], "chosen")
        self.assertEqual(data["model_reasoning_effort"], "xhigh")
        self.assertTrue(data["hooks"]["custom"])
        self.assertNotIn("component-atlas", data["mcp_servers"])
        self.assertEqual(data["mcp_servers"]["openaiDeveloperDocs"]["url"], "https://developers.openai.com/mcp")

    def test_mcp_collision_fails_closed(self):
        self.json_write(".claude.json", {"mcpServers": {"openaiDeveloperDocs": {"url": "https://company"}}})
        with self.assertRaisesRegex(ValueError, "Different local connection"):
            self.build()

    def test_retired_linear_servers_are_removed_while_foreign_kept(self):
        self.json_write(".claude.json", {
            "mcpServers": {
                "linear": {"type": "http", "url": "https://mcp.linear.app/mcp/readonly"},
                "custom-linear": {"type": "http", "url": "https://company.example/linear"},
            }
        })
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '[mcp_servers.linear]\nurl = "https://mcp.linear.app/mcp/readonly"\n\n'
            '[mcp_servers.linear-write]\nurl = "https://mcp.linear.app/mcp"\nenabled = false\n\n'
            '[mcp_servers.custom]\nurl = "https://custom.example/mcp"\n',
            encoding="utf-8",
        )
        self.build().apply()
        claude_mcp = sync.read_json(self.home / ".claude.json")["mcpServers"]
        self.assertNotIn("linear", claude_mcp)
        self.assertIn("custom-linear", claude_mcp)
        self.assertIn("openaiDeveloperDocs", claude_mcp)
        codex_mcp = sync.tomllib.loads(path.read_text(encoding="utf-8"))["mcp_servers"]
        self.assertNotIn("linear", codex_mcp)
        self.assertNotIn("linear-write", codex_mcp)
        self.assertIn("custom", codex_mcp)
        self.assertIn("openaiDeveloperDocs", codex_mcp)

    def test_retired_codex_linear_edges_and_owned_upgrade(self):
        # Quoted TOML header is retired; linear-write without enabled=false is foreign and kept.
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '[mcp_servers."linear"]\nurl = "https://mcp.linear.app/mcp/readonly"\n\n'
            '[mcp_servers.linear-write]\nurl = "https://mcp.linear.app/mcp"\n',
            encoding="utf-8",
        )
        self.build("windows", "codex").apply()
        codex_mcp = sync.tomllib.loads(path.read_text(encoding="utf-8"))["mcp_servers"]
        self.assertNotIn("linear", codex_mcp)
        self.assertEqual(codex_mcp["linear-write"], {"url": "https://mcp.linear.app/mcp"})

        with tempfile.TemporaryDirectory(prefix="ai sync owned linear ") as extra:
            home2 = Path(extra) / "home"
            obj = sync.Sync(home2, "windows", "all")
            obj.plan()
            obj.apply()
            # Simulate prior ledger ownership of linear/linear-write across clients, with modified configs.
            state_path = home2 / ".local/state/dotfiles/ai/managed.json"
            state = sync.read_json(state_path)
            codex_rel = str(Path(".codex/config.toml"))
            state[codex_rel]["keys"].append({"path": ["mcp_servers", "linear", "url"], "value": "https://mcp.linear.app/mcp/readonly"})
            state[codex_rel]["keys"].append({"path": ["mcp_servers", "linear-write", "url"], "value": "https://mcp.linear.app/mcp"})
            state[codex_rel]["keys"].append({"path": ["mcp_servers", "linear-write", "enabled"], "value": False})
            state[".claude.json"]["keys"].append({"path": ["mcpServers", "linear", "url"], "value": "https://mcp.linear.app/mcp/readonly"})
            ag_rel = str(Path(".gemini/config/mcp_config.json"))
            state[ag_rel]["keys"].append({"path": ["mcpServers", "linear", "url"], "value": "https://mcp.linear.app/mcp/readonly"})
            state_path.write_text(sync.json_text(state), encoding="utf-8")

            # Modified Codex linear conflicts; omitting enabled=false on owned linear-write also conflicts.
            cfg = home2 / ".codex/config.toml"
            cfg_base = cfg.read_text(encoding="utf-8")
            cfg.write_text(cfg_base + '\n[mcp_servers.linear]\nurl = "https://custom.linear/mcp"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflict: managed key modified"):
                sync.Sync(home2, "windows", "codex").plan()
            cfg.write_text(cfg_base + '\n[mcp_servers.linear-write]\nurl = "https://mcp.linear.app/mcp"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflict: managed key modified"):
                sync.Sync(home2, "windows", "codex").plan()

            # Claude and Antigravity owned linear with extra keys fail closed.
            claude_json = home2 / ".claude.json"
            claude_doc = sync.read_json(claude_json)
            claude_doc["mcpServers"]["linear"] = {"type": "http", "url": "https://mcp.linear.app/mcp/readonly", "headers": {"X-Test": "1"}}
            claude_json.write_text(sync.json_text(claude_doc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflict: managed key modified"):
                sync.Sync(home2, "windows", "claude").plan()
            ag_json = home2 / ".gemini/config/mcp_config.json"
            ag_doc = sync.read_json(ag_json)
            ag_doc["mcpServers"]["linear"] = {"url": "https://mcp.linear.app/mcp/readonly", "headers": {"X-Test": "1"}}
            ag_json.write_text(sync.json_text(ag_doc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflict: managed key modified"):
                sync.Sync(home2, "windows", "antigravity").plan()

            # Inline TOML form with our retired URL fails closed instead of silently claiming ownership.
            cfg.write_text('[mcp_servers]\nlinear = { url = "https://mcp.linear.app/mcp/readonly" }\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Complex linear MCP format"):
                sync.Sync(home2, "windows", "codex").plan()

    def test_atlas_reintroduction_is_conflict(self):
        self.build().apply()
        path = self.home / ".claude.json"
        document = sync.read_json(path)
        document["mcpServers"]["component-atlas"] = {"command": "changed"}
        self.json_write(".claude.json", document)
        with self.assertRaisesRegex(ValueError, "managed key modified"):
            self.build()

    def test_scalar_codex_connection_is_controlled_error(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir()
        path.write_text('[mcp_servers]\nopenaiDeveloperDocs = "custom"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Different local connection"):
            self.build()

    def test_scalar_codex_mcp_container_is_controlled_error(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir()
        path.write_text('mcp_servers = "corporate"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must be a table"):
            self.build()

    def test_windows_update_copies_files_without_displacing_directory(self):
        source = Path(self.tmp.name) / "Source With Spaces"
        shutil.copytree(sync.ROOT / "ai", source / "ai")
        first = sync.Sync(self.home, "windows", "claude", root=source)
        first.plan()
        first.apply()
        skill = source / "ai/skills/clarify-change/SKILL.md"
        original = skill.read_text(encoding="utf-8")
        skill.write_text(original + "\nUpdated fixture.\n", encoding="utf-8")
        (skill.parent / "new-reference.md").write_text("New fixture.\n", encoding="utf-8")
        update = sync.Sync(self.home, "windows", "claude", root=source)
        operations = update.plan()
        self.assertFalse(any(item["before"]["kind"] == "dir" or item["after"]["kind"] == "dir" for item in operations))
        # Simulate a crash after the first file replacement and before the next.
        backup = update.state_dir / "backups/interrupted-fixture"
        backup.mkdir()
        (backup / "transaction.json").write_text(json.dumps({
            "home": str(self.home), "status": "prepared", "operations": operations}), encoding="utf-8")
        sync.restore(Path(operations[0]["path"]), operations[0]["after"])
        update.rollback(backup)
        self.assertEqual((self.home / ".claude/skills/clarify-change/SKILL.md").read_text(encoding="utf-8"), original)
        update = sync.Sync(self.home, "windows", "claude", root=source)
        update.plan()
        update.apply()
        self.assertEqual((self.home / ".claude/skills/clarify-change/SKILL.md").read_bytes(), skill.read_bytes())

    def test_rollback_path_traversal_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "traversal"):
            sync.safe_path(self.home / "../outside", self.home)

    def test_interrupted_transaction_is_recoverable(self):
        obj = self.build()
        backup = obj.apply()
        journal = sync.read_json(backup / "transaction.json")
        journal["status"] = "prepared"
        first = journal["operations"][0]
        sync.restore(Path(first["path"]), first["before"])
        (backup / "transaction.json").write_text(json.dumps(journal), encoding="utf-8")
        obj.rollback(backup)
        self.assertFalse(obj.state_path.exists())

    def test_failed_automatic_restore_can_be_retried(self):
        obj = self.build()
        real = sync.restore
        count = 0
        def failing(path, value):
            nonlocal count
            count += 1
            if count in {3, 4}:
                raise OSError("fixture failure")
            return real(path, value)
        with patch.object(sync, "restore", side_effect=failing):
            with self.assertRaises(OSError):
                obj.apply()
        backup = next((obj.state_dir / "backups").iterdir())
        self.assertEqual(sync.read_json(backup / "transaction.json")["status"], "needs-recovery")
        obj.rollback(backup)
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())

    @unittest.skipUnless(os.name == "nt", "Native Windows junction protection")
    def test_windows_junction_parent_rejected(self):
        outside = Path(self.tmp.name) / "Outside"
        outside.mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.home / ".claude"), str(outside)], check=True, capture_output=True)
        with self.assertRaisesRegex(ValueError, "Linked directory"):
            self.build()
        self.assertEqual(list(outside.iterdir()), [])

    def test_selected_client_only(self):
        self.build(clients="claude").apply()
        self.assertFalse((self.home / ".codex").exists())
        self.assertFalse((self.home / ".agents").exists())
        self.build(clients="codex").apply()
        self.assertEqual(self.build().operations, [])

    def test_lock_not_deleted_by_second_invocation(self):
        state = self.home / ".local/state/dotfiles/ai"
        state.mkdir(parents=True)
        lock = state / "sync.lock"
        lock.write_text("owner", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPTS / "sync-ai.py"), "apply",
            "--platform", "windows", "--home", str(self.home)], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(lock.read_text(), "owner")

    @unittest.skipIf(os.name == "nt", "Linux symlink deployment only")
    def test_linux_links_hooks_and_legacy_migration(self):
        path = self.home / ".agents/skills/clarify-change"
        path.parent.mkdir(parents=True)
        path.symlink_to(sync.ROOT / "codex/.agents/skills/clarify-change")
        atlas = path.parent / "frontend-task"
        atlas.symlink_to(self.home / "dev/project-atlas/skills/frontend-task")
        self.json_write(".claude/settings.json", {"hooks": {"Stop": [{"hooks": [{"command": "company"}]}]}})
        self.build("linux").apply()
        self.assertEqual(path.resolve(), sync.ROOT / "ai/skills/clarify-change")
        self.assertFalse(atlas.is_symlink())
        self.assertFalse((self.home / ".codex/agents/reviewer-web.toml").is_symlink())
        settings = sync.read_json(self.home / ".claude/settings.json")
        self.assertEqual(len(settings["hooks"]["Stop"]), 3)  # company, project gate, notify
        self.assertEqual(self.build("linux").operations, [])
        self.assertTrue((self.home / ".codex/AGENTS.md").is_file())
        self.assertFalse((self.home / ".codex/AGENTS.md").is_symlink())
        self.assertFalse((self.home / ".local/state/dotfiles/codex-agents/managed.json").exists())

    @unittest.skipIf(os.name == "nt", "Linux symlink deployment only")
    def test_linux_sandbox_keys_and_entries(self):
        self.json_write(".claude/settings.json", {"sandbox": {"filesystem": {"denyRead": ["~/private"]},
                                                              "network": {"allowedDomains": ["github.com"]}}})
        self.build("linux", "claude").apply()
        sandbox = sync.read_json(self.home / ".claude/settings.json")["sandbox"]
        self.assertIs(sandbox["enabled"], False)
        self.assertIs(sandbox["autoAllowBashIfSandboxed"], False)
        self.assertIs(sandbox["allowUnsandboxedCommands"], True)
        self.assertEqual(sandbox["network"], {"allowedDomains": ["github.com"]}, "network stays the user's")
        self.assertEqual(sandbox["filesystem"]["denyRead"], ["~/private", *sync.SANDBOX_DENY_READ])
        for path in ("~/.env", "~/.env.op", "~/.ssh", "~/.gnupg", "~/.aws", "~/.git-credentials",
                     "~/.config/gh/hosts.yml", "~/.claude.json", "~/.claude/.credentials.json", "~/.codex/auth.json",
                     "~/.t3/userdata/secrets", "~/.t3/userdata/clerk", "~/.t3/service.env"):
            self.assertIn(path, sandbox["filesystem"]["denyRead"])
        # No read glob that makes Claude Code walk the whole HOME.
        self.assertFalse([p for p in sandbox["filesystem"]["denyRead"] if p.startswith("~/**")])
        self.assertEqual(sandbox["filesystem"]["allowRead"], ["~/.ssh/allowed_signers"])
        self.assertEqual(sandbox["filesystem"]["denyWrite"],
                         ["~/.local/state/dotfiles/ai", "~/.local/state/dotfiles/ai/workflow-grants"])
        self.assertEqual(sandbox["excludedCommands"], [
            "just ai-plan", "just ai-sync", "just ai-check", "just apply",
            "just plan", "just status", "just doctor", "just doctor-live",
            "git fetch *", "git pull *", "git push *", "git commit *", "gh *"])
        # Linux wildcard limit: write-list entries with *, ? or [ are skipped by Claude Code.
        self.assertFalse([p for p in sandbox["filesystem"]["denyWrite"] if set(p) & set("*?[")])
        self.assertEqual(self.build("linux", "claude").operations, [])
        path = self.home / ".claude/settings.json"
        data = sync.read_json(path)
        data["sandbox"]["enabled"] = True
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "managed key modified"):
            self.build("linux", "claude")

    @unittest.skipIf(os.name == "nt", "Linux symlink deployment only")
    def test_linux_sandbox_never_overrides_a_local_choice(self):
        self.json_write(".claude/settings.json", {"sandbox": {"enabled": True}})
        with self.assertRaisesRegex(ValueError, "different local value.*sandbox.enabled"):
            self.build("linux", "claude")

    @unittest.skipIf(os.name == "nt", "Linux symlink deployment only")
    def test_adopt_never_overwrites_a_local_security_key(self):
        for local in ({"sandbox": {"enabled": True}}, {"sandbox": {"allowUnsandboxedCommands": False}},
                      {"permissions": {"defaultMode": "default"}}):
            self.json_write(".claude/settings.json", local)
            adopted = sync.Sync(self.home, "linux", "claude", adopt=True)
            with self.assertRaisesRegex(ValueError, "different local value"):
                adopted.plan()
        # Other keys are still adopted from an earlier deployment.
        self.json_write(".claude/settings.json", {"language": "english"})
        sync.Sync(self.home, "linux", "claude", adopt=True).plan()

    def test_list_entries_keep_foreign_items_and_conflict_when_removed(self):
        self.json_write(".claude/settings.json", {"permissions": {"deny": ["Bash(curl *)"]},
                                                  "hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": []}]}})
        self.build().apply()
        settings = sync.read_json(self.home / ".claude/settings.json")
        self.assertEqual(settings["permissions"]["deny"][0], "Bash(curl *)")
        self.assertEqual(len(settings["permissions"]["deny"]), 1 + len(sync.DENY))
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 3)  # foreign, guard, pre-commit
        settings["permissions"]["deny"].remove("Read(**/.env)")
        self.json_write(".claude/settings.json", settings)
        with self.assertRaisesRegex(ValueError, "managed entry removed"):
            self.build()

    def test_codex_gets_the_same_guard_and_keeps_foreign_hooks(self):
        # Native platform: Linux mode needs symlinks, which Windows runners lack.
        platform = "windows" if os.name == "nt" else "linux"
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "company-audit"}]}
        self.json_write(".codex/hooks.json", {"hooks": {"PreToolUse": [foreign], "Stop": []}})
        self.build(platform, "codex").apply()
        hooks = sync.read_json(self.home / ".codex/hooks.json")["hooks"]
        self.assertEqual(hooks["PreToolUse"][0], foreign)
        self.assertEqual(hooks["PreToolUse"][1]["matcher"], "Bash|apply_patch")
        self.assertIn(".codex/hooks/ai-guard.py", hooks["PreToolUse"][1]["hooks"][0]["command"])
        self.assertNotIn("UserPromptSubmit", hooks, "Codex has no Workflow tool to opt in to")
        self.assertEqual((self.home / ".codex/hooks/ai-guard.py").read_text(),
                         (sync.ROOT / "ai/hooks/ai-guard.py").read_text())
        self.assertEqual(self.build(platform, "codex").operations, [])

    def test_new_key_never_overwrites_a_different_local_value(self):
        self.json_write(".claude/settings.json", {"statusLine": {"type": "command", "command": "my-status"}})
        with self.assertRaisesRegex(ValueError, "new key already has"):
            self.build()
        self.json_write(".claude/settings.json", {})
        self.build().apply()
        self.assertEqual(sync.read_json(self.home / ".claude/settings.json")["model"], "opus")
        self.assertEqual(self.build().operations, [])
        # The model is a default, never owned: a later /model or local choice survives.
        settings = sync.read_json(self.home / ".claude/settings.json")
        settings["model"] = "sonnet"
        self.json_write(".claude/settings.json", settings)
        self.assertEqual(self.build().operations, [])

    def test_deployed_codex_model_pins_are_removed_without_a_conflict(self):
        self.build().apply()
        config = self.home / ".codex/config.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text('model = "gpt-6-sol"\n' + text.replace(
            "[agents]\n", '[agents]\ndefault_subagent_model = "gpt-6-sol"\n'), encoding="utf-8")
        # Ledgers written before the pins were retired own the subagent model.
        state_path = self.home / ".local/state/dotfiles/ai/managed.json"
        state = sync.read_json(state_path)
        state[str(Path(".codex/config.toml"))]["keys"].append(
            {"path": ["agents", "default_subagent_model"], "value": "gpt-6-sol"})
        state_path.write_text(sync.json_text(state), encoding="utf-8")
        self.build().apply()
        document = sync.tomllib.loads(config.read_text(encoding="utf-8"))
        self.assertNotIn("model", document)
        self.assertNotIn("default_subagent_model", document["agents"])
        self.assertEqual(self.build().operations, [])

    @unittest.skipIf(os.name == "nt", "Linux mode links skills; no symlink privilege on Windows")
    def test_the_plain_notify_entry_of_an_earlier_sync_is_replaced(self):
        with patch.object(sync, "NOTIFY", sync.LEGACY_NOTIFY):
            self.build("linux").apply()
        self.build("linux").apply()
        stop = sync.read_json(self.home / ".claude/settings.json")["hooks"]["Stop"]
        self.assertNotIn(sync.LEGACY_NOTIFY, stop)
        self.assertEqual(stop.count(sync.NOTIFY), 1)
        self.assertEqual(self.build("linux").operations, [])

    @unittest.skipIf(os.name == "nt", "Linux mode links skills; no symlink privilege on Windows")
    def test_adopt_without_a_ledger_does_not_duplicate_the_notifier(self):
        with patch.object(sync, "NOTIFY", sync.LEGACY_NOTIFY):
            self.build("linux").apply()
        (self.home / ".local/state/dotfiles/ai/managed.json").unlink()
        adopted = sync.Sync(self.home, "linux", "both", adopt=True)
        adopted.plan()
        adopted.apply()
        stop = sync.read_json(self.home / ".claude/settings.json")["hooks"]["Stop"]
        self.assertEqual([entry for entry in stop if "claude-notify" in json.dumps(entry)], [sync.NOTIFY])

    @unittest.skipIf(os.name == "nt", "Linux mode links skills; no symlink privilege on Windows")
    def test_entries_no_longer_wanted_are_removed_and_legacy_notify_state_migrates(self):
        self.build("linux").apply()
        state_path = self.home / ".local/state/dotfiles/ai/managed.json"
        state = sync.read_json(state_path)
        key = ".claude/settings.json"
        state[key]["entries"] = [e for e in state[key]["entries"] if e[0] != ["hooks", "Stop"]]
        state[key]["entries"].append([["permissions", "deny"], "Read(~/retired/**)"])
        state[key]["notify"] = True
        state_path.write_text(sync.json_text(state))
        settings = sync.read_json(self.home / ".claude/settings.json")
        settings["permissions"]["deny"].append("Read(~/retired/**)")
        self.json_write(".claude/settings.json", settings)
        self.build("linux").apply()
        settings = sync.read_json(self.home / ".claude/settings.json")
        self.assertNotIn("Read(~/retired/**)", settings["permissions"]["deny"])
        self.assertEqual(settings["hooks"]["Stop"][-1], sync.NOTIFY)
        self.assertEqual(len(settings["hooks"]["Stop"]), 2)
        self.assertNotIn("notify", sync.read_json(state_path)[key])
        self.assertEqual(self.build("linux").operations, [])

    def test_invocation_policy_roles_and_hooks_come_from_one_source(self):
        sources = sys.modules["ai_sources"]
        skills = {p.name for p in (sync.ROOT / "ai/skills").iterdir() if p.is_dir()}
        self.assertEqual(skills, sources.IMPLICIT_SKILLS | sources.EXPLICIT_SKILLS)
        overrides = {route[1]: value for route, value in sync.CLAUDE_KEYS.items() if route[0] == "skillOverrides"}
        self.assertEqual({k for k, v in overrides.items() if v == "user-invocable-only"}, set(sources.USER_SKILLS))
        self.assertEqual({k for k, v in overrides.items() if v == "name-only"}, set(sources.NAMED_SKILLS))
        agents = sources.roles("claude", "linux")
        self.assertEqual(set(agents), {p.stem + ".md" for p in (sync.ROOT / "ai/roles").glob("*.json")})
        for text in agents.values():
            header = text.split("---")[1]
            self.assertIn("tools: Read, Glob, Grep", header)
            self.assertNotIn("Bash", header, "Roles are read-only")
        self.assertNotIn("haiku", "".join(agents.values()))
        self.assertEqual(set(sources.hook_scripts()), {"ai-guard.py", "project-gate.py", "statusline.py"})

    def test_adopt_takes_over_an_earlier_deployment_without_a_ledger(self):
        revision = "ffd31373936d8ef55ba5f95db5ca9bd12ed326ab"
        if subprocess.run(["git", "-C", str(sync.ROOT), "cat-file", "-e", revision],
                          capture_output=True).returncode:
            # A skip must not hide a shallow checkout in CI (validate.yml uses fetch-depth: 0).
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail(f"CI checkout lacks {revision}: set fetch-depth: 0")
            self.skipTest("history not available in this checkout")
        def old(path):
            return subprocess.run(["git", "-C", str(sync.ROOT), "show", f"{revision}:{path}"],
                                  capture_output=True, check=True).stdout
        skill = self.home / ".claude/skills/clarify-change"
        for name in ("SKILL.md", "agents/openai.yaml"):
            (skill / name).parent.mkdir(parents=True, exist_ok=True)
            data = old(f"ai/skills/clarify-change/{name}")
            # Use the other line ending than this checkout (autocrlf may give CRLF),
            # so the old copy is a real conflict whether or not the skill changed since.
            if b"\r\n" not in (sync.ROOT / f"ai/skills/clarify-change/{name}").read_bytes():
                data = data.replace(b"\n", b"\r\n")
            (skill / name).write_bytes(data)
        claude_md = self.home / ".claude/CLAUDE.md"
        claude_md.write_bytes(b"<!-- Generated by scripts/render-ai.py from ai/. Edit the source. -->\n\nold rules\n")
        self.json_write(".claude/settings.json", {"skillOverrides": {"test-driven-development": "user-invocable-only"}})
        with self.assertRaisesRegex(ValueError, "foreign target"):
            self.build(clients="claude")
        adopted = sync.Sync(self.home, "windows", "claude", adopt=True)
        adopted.plan()
        self.assertIn(str(skill), adopted.adopted)
        self.assertIn(str(claude_md), adopted.adopted)
        adopted.apply()
        self.assertEqual(sync.read_json(self.home / ".claude/settings.json")["skillOverrides"]["test-driven-development"],
                         "name-only")
        self.assertEqual(self.build(clients="claude").operations, [])

    def test_windows_ledger_moves_out_of_appdata_and_old_backups_still_roll_back(self):
        self.build().apply()
        new = self.home / ".local/state/dotfiles/ai"
        old = self.home / "AppData/Local/dotfiles/ai"
        old.parent.mkdir(parents=True)
        new.rename(old)
        # A later user edit of a managed key must still be caught from the old ledger.
        carried = self.build()
        self.assertEqual(carried.state_source, old / "managed.json")
        self.assertEqual([op["path"] for op in carried.operations], [str(new / "managed.json")])
        carried.apply()
        self.assertTrue((new / "managed.json").is_file() and (old / "managed.json").is_file())
        self.assertEqual(self.build().operations, [])
        settings = sync.read_json(self.home / ".claude/settings.json")
        settings["language"] = "french"
        self.json_write(".claude/settings.json", settings)
        with self.assertRaisesRegex(ValueError, "managed key modified"):
            self.build()

    def test_msix_virtualized_ledger_is_found(self):
        self.build().apply()
        new = self.home / ".local/state/dotfiles/ai"
        msix = self.home / "AppData/Local/Packages/Claude_x/LocalCache/Local/dotfiles/ai"
        msix.parent.mkdir(parents=True)
        new.rename(msix)
        carried = self.build()
        self.assertEqual(carried.state_source, msix / "managed.json")
        self.assertEqual(len(carried.operations), 1)

    def test_adopt_never_takes_foreign_content(self):
        path = self.home / ".claude/skills/clarify-change/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("my own skill", encoding="utf-8")
        adopted = sync.Sync(self.home, "windows", "claude", adopt=True)
        with self.assertRaisesRegex(ValueError, "foreign target"):
            adopted.plan()
        self.assertEqual(path.read_text(encoding="utf-8"), "my own skill")

    @unittest.skipIf(os.name == "nt", "No privileged symlink creation on Windows")
    def test_symlink_parent_rejected(self):
        other = self.home / "elsewhere"
        other.mkdir()
        (self.home / ".claude").symlink_to(other)
        with self.assertRaisesRegex(ValueError, "Linked directory"):
            self.build()

    def test_antigravity_windows_deploy_preserves_local_state_and_rolls_back(self):
        # Antigravity App creates an empty 0-byte mcp_config.json and owns config.json.
        (self.home / ".gemini/config").mkdir(parents=True)
        (self.home / ".gemini/config/mcp_config.json").write_text("", encoding="utf-8")
        app_config = {"plugins": {"swarm": {"enabled": True}}, "userSettings": {"remoteControlHostname": "pc-1"}}
        self.json_write(".gemini/config/config.json", app_config)
        self.json_write(".gemini/config/hooks.json", {
            "custom-plugin": {"Stop": [{"command": "echo ok"}]},
            "notify": {"Stop": [{"type": "command", "command": "custom-notify"}]},
        })
        self.json_write(".gemini/antigravity-cli/settings.json", {
            "model": "Orchestrator (Neon)",
            "trustedWorkspaces": ["/repo"],
            "permissions": {"allow": ["command(git status)"]},
        })
        backup = self.build("windows", "antigravity").apply()
        self.assertIsNotNone(backup)
        self.assertTrue((self.home / ".gemini/AGENTS.md").is_file())
        self.assertFalse((self.home / ".gemini/config/AGENTS.md").exists(), "avoid duplicate global rules")
        self.assertFalse((self.home / ".gemini/config/GEMINI.md").exists(), "avoid duplicate global rules")
        self.assertFalse((self.home / ".gemini/config/agents").exists(), "no persistent single-task custom agents")
        self.assertTrue((self.home / ".gemini/config/skills/engineering-flow/SKILL.md").is_file())
        self.assertFalse((self.home / ".gemini/config/skills/verify").exists())
        self.assertFalse((self.home / ".gemini/config/skills/cachyos-host-audit").exists())
        self.assertTrue((self.home / ".gemini/config/hooks/ai-guard.py").is_file())
        self.assertTrue((self.home / ".gemini/config/hooks/project-gate.py").is_file())
        self.assertFalse((self.home / ".gemini/config/hooks/statusline.py").exists())
        # App config.json is never touched.
        self.assertEqual(sync.read_json(self.home / ".gemini/config/config.json"), app_config)
        hooks = sync.read_json(self.home / ".gemini/config/hooks.json")
        self.assertIn("custom-plugin", hooks)
        self.assertEqual(hooks["notify"], {"Stop": [{"type": "command", "command": "custom-notify"}]})
        self.assertTrue(hooks["project-gate"]["SessionStart"][0]["command"].endswith(" session-start"))
        matcher = re.compile(hooks["ai-guard"]["PreToolUse"][0]["matcher"])
        for tool in ("run_command", "read_file", "view_file", "write_file", "edit_file",
                     "write_to_file", "replace_file_content", "multi_replace_file_content",
                     "run_workflow", "swarm", "schedule", "send_message", "call_mcp_tool", "mcp_linear_list"):
            self.assertTrue(matcher.search(tool), tool)
        for tool in ("search_web", "update_focus", "xmcp_a"):
            self.assertFalse(matcher.search(tool), tool)
        ag_mcp = sync.read_json(self.home / ".gemini/config/mcp_config.json")["mcpServers"]
        self.assertEqual(
            ag_mcp["engram"],
            {"command": "engram", "args": ["mcp", "--tools=core,mem_list_projects"]},
        )
        cli = sync.read_json(self.home / ".gemini/antigravity-cli/settings.json")
        self.assertEqual(cli["$schema"], "https://antigravity.google/schemas/v1/settings.json")
        self.assertEqual(cli["agentMode"], "auto")
        self.assertIs(cli["enableTerminalSandbox"], True)
        self.assertEqual(cli["artifactReviewPolicy"], "asks-for-review")
        self.assertEqual(cli["usageIndicators"], ["context", "quota", "reset"])
        self.assertEqual(cli["colorScheme"], "adaptive")
        self.assertNotIn("queuedMessages", cli)
        self.assertEqual(cli["model"], "Orchestrator (Neon)")
        self.assertEqual(cli["trustedWorkspaces"], ["/repo"])
        self.assertEqual(cli["permissions"]["allow"], ["command(git status)"])
        self.assertTrue(any(r.endswith("/.config/antigravity/byok-secrets.json)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/.gemini/antigravity/byok-secrets.json)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/.t3/userdata/secrets)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/.t3/userdata/clerk)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/.t3/service.env)") for r in cli["permissions"]["deny"]))
        self.assertFalse(any(".t3/userdata/providers" in r for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/AppData/Roaming/antigravity/byok-secrets.json)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.endswith("/AppData/Roaming/GitHub CLI/hosts.yml)") for r in cli["permissions"]["deny"]))
        self.assertTrue(any(r.startswith("write_file(") and r.endswith("/workflow-grants)") for r in cli["permissions"]["deny"]))
        self.assertEqual(self.build("windows", "antigravity").operations, [])
        # Rollback restores every file cleanly.
        sync.Sync(self.home, "windows", "antigravity").rollback(backup)
        self.assertFalse((self.home / ".gemini/AGENTS.md").exists())
        self.assertEqual((self.home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"), "")
        self.assertEqual(sync.read_json(self.home / ".gemini/config/hooks.json"),
                         {"custom-plugin": {"Stop": [{"command": "echo ok"}]},
                          "notify": {"Stop": [{"type": "command", "command": "custom-notify"}]}})

    def test_antigravity_retires_legacy_config_agents_md_and_keeps_foreign(self):
        legacy = self.home / ".gemini/config/AGENTS.md"
        legacy.parent.mkdir(parents=True)
        generated = sync.instructions("antigravity", "windows", sync.ROOT)
        legacy.write_text(generated, encoding="utf-8")
        # 1. Previously managed legacy copy is deleted and restored cleanly on rollback.
        first = self.build("windows", "antigravity")
        first.state[str(legacy.relative_to(self.home))] = {"value": sync.snapshot(legacy)}
        first.next_state = sync.copy.deepcopy(first.state)
        first.operations.clear()
        first.asset_expected.clear()
        first.plan()
        backup = first.apply()
        self.assertIsNotNone(backup)
        self.assertTrue((self.home / ".gemini/AGENTS.md").is_file())
        self.assertFalse(legacy.exists())
        self.assertEqual(self.build("windows", "antigravity").operations, [])
        sync.Sync(self.home, "windows", "antigravity").rollback(backup)
        self.assertTrue(legacy.is_file())
        self.assertEqual(legacy.read_text(encoding="utf-8"), generated)
        self.assertFalse((self.home / ".gemini/AGENTS.md").exists())
        # 2. Recognized repo-generated copy without a ledger is retired cleanly.
        with tempfile.TemporaryDirectory(prefix="ai sync legacy ") as tmp2:
            home2 = Path(tmp2) / "home"
            legacy2 = home2 / ".gemini/config/AGENTS.md"
            legacy2.parent.mkdir(parents=True)
            legacy2.write_text(generated, encoding="utf-8")
            obj2 = sync.Sync(home2, "windows", "antigravity")
            obj2.plan()
            obj2.apply()
            self.assertTrue((home2 / ".gemini/AGENTS.md").is_file())
            self.assertFalse(legacy2.exists())
            self.assertEqual(sync.Sync(home2, "windows", "antigravity").plan(), [])
        # 3. Foreign user-authored copy is left untouched.
        with tempfile.TemporaryDirectory(prefix="ai sync foreign ") as tmp3:
            home3 = Path(tmp3) / "home"
            foreign = home3 / ".gemini/config/AGENTS.md"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("# My custom personal notes\n", encoding="utf-8")
            obj3 = sync.Sync(home3, "windows", "antigravity")
            obj3.plan()
            obj3.apply()
            self.assertTrue((home3 / ".gemini/AGENTS.md").is_file())
            self.assertEqual(foreign.read_text(encoding="utf-8"), "# My custom personal notes\n")
        # 4. Concurrent replacement of a recognized legacy copy fails closed.
        with tempfile.TemporaryDirectory(prefix="ai sync race ") as tmp4:
            home4 = Path(tmp4) / "home"
            raced = home4 / ".gemini/config/AGENTS.md"
            raced.parent.mkdir(parents=True)
            raced.write_text(generated, encoding="utf-8")
            obj4 = sync.Sync(home4, "windows", "antigravity")
            real_recognized = obj4.recognized

            def replace_on_check(path, value):
                result = real_recognized(path, value)
                if path == raced and result:
                    raced.write_text("# Replaced concurrently\n", encoding="utf-8")
                return result

            with patch.object(obj4, "recognized", side_effect=replace_on_check):
                with self.assertRaisesRegex(ValueError, "Concurrent change while reading"):
                    obj4.plan()
        # 5. Symlink into the repo is retired; foreign symlink is preserved.
        if os.name != "nt":
            with tempfile.TemporaryDirectory(prefix="ai sync links ") as tmp5:
                home5 = Path(tmp5) / "home"
                repo_link = home5 / ".gemini/config/AGENTS.md"
                repo_link.parent.mkdir(parents=True)
                repo_link.symlink_to(sync.ROOT / "ai/adapters/antigravity.md")
                obj5 = sync.Sync(home5, "linux", "antigravity")
                obj5.plan()
                obj5.apply()
                self.assertTrue((home5 / ".gemini/AGENTS.md").is_file())
                self.assertFalse(repo_link.exists() or repo_link.is_symlink())
            with tempfile.TemporaryDirectory(prefix="ai sync extlink ") as tmp6:
                home6 = Path(tmp6) / "home"
                outside = Path(tmp6) / "custom-agents.md"
                outside.write_text("# Foreign linked rules\n", encoding="utf-8")
                ext_link = home6 / ".gemini/config/AGENTS.md"
                ext_link.parent.mkdir(parents=True)
                ext_link.symlink_to(outside)
                obj6 = sync.Sync(home6, "linux", "antigravity")
                obj6.plan()
                obj6.apply()
                self.assertTrue(ext_link.is_symlink())
                self.assertEqual(ext_link.read_text(encoding="utf-8"), "# Foreign linked rules\n")

    def test_antigravity_retires_managed_verify_and_keeps_user_defaults(self):
        # Simulate a prior Windows deployment that still owned `.gemini/config/skills/verify`.
        verify_dir = self.home / ".gemini/config/skills/verify"
        (verify_dir / "agents").mkdir(parents=True)
        skill_bytes = (sync.ROOT / "ai/skills/verify/SKILL.md").read_bytes()
        yaml_bytes = (sync.ROOT / "ai/skills/verify/agents/openai.yaml").read_bytes()
        (verify_dir / "SKILL.md").write_bytes(skill_bytes)
        (verify_dir / "agents/openai.yaml").write_bytes(yaml_bytes)
        (verify_dir / "empty-subdir").mkdir()
        first = self.build("windows", "antigravity")
        first.state[str(verify_dir.relative_to(self.home))] = {"value": sync.snapshot(verify_dir, skip_python_cache=True)}
        first.next_state = sync.copy.deepcopy(first.state)
        first.operations.clear()
        first.asset_expected.clear()
        first.plan()
        backup = first.apply()
        self.assertIsNotNone(backup)
        self.assertFalse(verify_dir.exists())
        self.assertEqual(self.build("windows", "antigravity").operations, [])
        # Rollback restores the retired verify directory and its files cleanly.
        sync.Sync(self.home, "windows", "antigravity").rollback(backup)
        self.assertTrue((verify_dir / "SKILL.md").is_file())
        self.assertEqual((verify_dir / "SKILL.md").read_bytes(), skill_bytes)
        self.assertEqual((verify_dir / "agents/openai.yaml").read_bytes(), yaml_bytes)
        # Local changes to a non-owned default (colorScheme) or a foreign key must not conflict.
        self.build("windows", "antigravity").apply()
        cli_path = self.home / ".gemini/antigravity-cli/settings.json"
        cli = sync.read_json(cli_path)
        cli["colorScheme"] = "tokyo night"
        cli["queuedMessages"] = "send-immediately"
        self.json_write(".gemini/antigravity-cli/settings.json", cli)
        self.assertEqual(self.build("windows", "antigravity").operations, [])

    def test_antigravity_retires_managed_linear_and_keeps_custom_url(self):
        self.json_write(".gemini/config/mcp_config.json", {"mcpServers": None})
        with self.assertRaisesRegex(ValueError, "mcpServers must be a JSON object"):
            self.build("windows", "antigravity")
        # A local linear entry with a conflicting serverUrl is not ours and stays untouched.
        self.json_write(".gemini/config/mcp_config.json",
                        {"mcpServers": {"linear": {"url": "https://mcp.linear.app/mcp/readonly",
                                                   "serverUrl": "https://other.example/mcp"}}})
        self.build("windows", "antigravity").apply()
        kept = sync.read_json(self.home / ".gemini/config/mcp_config.json")["mcpServers"]
        self.assertIn("linear", kept)
        # On a home with our retired linear URL, sync removes it while keeping custom servers.
        with tempfile.TemporaryDirectory(prefix="ai sync linear ") as extra_tmp:
            home2 = Path(extra_tmp) / "home"
            cfg = home2 / ".gemini/config/mcp_config.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({
                "mcpServers": {
                    "linear": {"url": "https://mcp.linear.app/mcp/readonly"},
                    "custom": {"url": "https://example.invalid/mcp"},
                }
            }), encoding="utf-8")
            obj = sync.Sync(home2, "windows", "antigravity")
            obj.plan()
            obj.apply()
            mcp = sync.read_json(cfg)["mcpServers"]
            self.assertNotIn("linear", mcp)
            self.assertEqual(mcp["custom"], {"url": "https://example.invalid/mcp"})

    def test_retires_previously_managed_skills_and_roles(self):
        self.build("windows", "all").apply()
        # Simulate prior managed retired skill, retired role and retired skillOverride.
        retired_skill = self.home / ".claude/skills/tessera"
        retired_skill.mkdir(parents=True)
        (retired_skill / "SKILL.md").write_text("old tessera", encoding="utf-8")
        retired_role = self.home / ".claude/agents/reuse-scout.md"
        retired_role.write_text("old scout", encoding="utf-8")
        retired_codex_role = self.home / ".codex/agents/catalog-writer.toml"
        retired_codex_role.write_text('name = "catalog-writer"\n', encoding="utf-8")
        settings = sync.read_json(self.home / ".claude/settings.json")
        settings["skillOverrides"]["to-tickets"] = "user-invocable-only"
        settings["skillOverrides"]["handoff"] = "name-only"
        self.json_write(".claude/settings.json", settings)
        state = sync.read_json(self.home / ".local/state/dotfiles/ai/managed.json")
        state[str(retired_skill.relative_to(self.home))] = {"value": sync.snapshot(retired_skill)}
        state[str(retired_role.relative_to(self.home))] = {"value": sync.snapshot(retired_role)}
        state[str(retired_codex_role.relative_to(self.home))] = {"value": sync.snapshot(retired_codex_role)}
        settings_key = str(Path(".claude/settings.json"))
        state[settings_key]["keys"] = [
            item for item in state[settings_key]["keys"]
            if item.get("path") != ["skillOverrides", "to-tickets"]
        ]
        state[settings_key]["keys"].append(
            {"path": ["skillOverrides", "to-tickets"], "value": "user-invocable-only"}
        )
        (self.home / ".local/state/dotfiles/ai/managed.json").write_text(sync.json_text(state), encoding="utf-8")
        self.build("windows", "all").apply()
        self.assertFalse(retired_skill.exists())
        self.assertFalse(retired_role.exists())
        self.assertFalse(retired_codex_role.exists())
        updated_settings = sync.read_json(self.home / ".claude/settings.json")
        self.assertNotIn("to-tickets", updated_settings["skillOverrides"])
        self.assertEqual(updated_settings["skillOverrides"]["handoff"], "name-only")
        self.assertEqual(self.build("windows", "all").operations, [])

    def test_antigravity_cli_may_drop_keys_equal_to_its_defaults(self):
        self.build("windows", "antigravity").apply()
        cli_path = self.home / ".gemini/antigravity-cli/settings.json"
        cli = sync.read_json(cli_path)
        # The CLI rewrites settings.json without keys that equal its schema defaults.
        for name in ("agentMode", "artifactReviewPolicy", "colorScheme"):
            del cli[name]
        self.json_write(".gemini/antigravity-cli/settings.json", cli)
        # colorScheme is a first-deployment default only, so its absence is kept too.
        self.assertEqual(self.build("windows", "antigravity").operations, [])
        # A real local change to an omitted key is still a conflict.
        for name, value in (("agentMode", "accept-edits"), ("artifactReviewPolicy", "always-proceed")):
            changed = dict(cli, **{name: value})
            self.json_write(".gemini/antigravity-cli/settings.json", changed)
            with self.assertRaisesRegex(ValueError, f"managed key modified.*{name}"):
                self.build("windows", "antigravity")
        # A source value that is no longer the CLI default is written back where the CLI dropped it.
        self.json_write(".gemini/antigravity-cli/settings.json", cli)
        with patch.dict(sync.ANTIGRAVITY_CLI_KEYS, {("agentMode",): "plan"}):
            written = self.build("windows", "antigravity")
        self.assertIn(str(cli_path), [op["path"] for op in written.operations])

    def test_antigravity_adopt_never_overrides_security_keys(self):
        self.json_write(".gemini/antigravity-cli/settings.json", {"agentMode": "default"})
        adopted = sync.Sync(self.home, "windows", "antigravity", adopt=True)
        with self.assertRaisesRegex(ValueError, "different local value.*agentMode"):
            adopted.plan()

    @unittest.skipIf(os.name == "nt", "Linux symlink deployment only")
    def test_antigravity_linux_links_and_python3_hooks(self):
        self.build("linux", "antigravity").apply()
        self.assertTrue((self.home / ".gemini/config/skills/cachyos-host-audit").is_symlink())
        hooks = sync.read_json(self.home / ".gemini/config/hooks.json")
        self.assertTrue(hooks["ai-guard"]["PreToolUse"][0]["hooks"][0]["command"].startswith("python3 "))
        self.assertEqual(hooks["notify"]["Stop"][0]["command"], sync.ANTIGRAVITY_NOTIFY)
        cli = sync.read_json(self.home / ".gemini/antigravity-cli/settings.json")
        self.assertFalse(any("AppData/Roaming/GitHub CLI" in r for r in cli["permissions"]["deny"]))
        self.assertEqual(self.build("linux", "antigravity").operations, [])

    def test_client_selector_supports_all_and_comma_lists(self):
        self.assertEqual(sync.parse_clients("all"), {"claude", "codex", "antigravity"})
        self.assertEqual(sync.parse_clients("both"), {"claude", "codex"})
        self.assertEqual(sync.parse_clients("claude,antigravity"), {"claude", "antigravity"})
        with self.assertRaisesRegex(ValueError, "Unknown client"):
            sync.parse_clients("claude,unknown")

    def test_local_rules_overlay_appended_on_windows_and_cleanly_removed(self):
        overlay = self.home / ".config/dotfiles/ai-rules.local.md"
        overlay.parent.mkdir(parents=True)
        marker = "## Local work rules\n- Use ACME- keys for work PRs."
        overlay.write_text(marker + "\n", encoding="utf-8")
        self.build("windows", "all").apply()
        targets = (
            self.home / ".claude/CLAUDE.md",
            self.home / ".codex/AGENTS.md",
            self.home / ".gemini/AGENTS.md",
        )
        for target in targets:
            content = target.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("<!-- Generated by scripts/render-ai.py from ai/. Edit the source. -->"))
            self.assertIn(marker, content)
        self.assertFalse((self.home / ".codex/AGENTS.override.md").exists())
        self.assertEqual(self.build("windows", "all").operations, [])
        # Versioned Codex output stays pure and never incorporates machine-local rules.
        from ai_sources import codex_outputs
        for content in codex_outputs().values():
            self.assertNotIn("ACME-", content)
        overlay.unlink()
        self.build("windows", "all").apply()
        for target in targets:
            self.assertNotIn("ACME-", target.read_text(encoding="utf-8"))
        self.assertFalse((self.home / ".codex/AGENTS.override.md").exists())

    @unittest.skipIf(os.name == "nt", "Linux contract")
    def test_local_rules_overlay_on_linux_merged_directly_into_codex_agents_md(self):
        codex_md = self.home / ".codex/AGENTS.md"
        override = self.home / ".codex/AGENTS.override.md"
        overlay = self.home / ".config/dotfiles/ai-rules.local.md"
        overlay.parent.mkdir(parents=True)
        marker = "## Local work rules\n- Use ACME- keys for work PRs."
        overlay.write_text(marker + "\n", encoding="utf-8")
        self.build("linux", "all").apply()
        self.assertTrue(codex_md.is_file() and not codex_md.is_symlink())
        self.assertIn(marker, codex_md.read_text(encoding="utf-8"))
        self.assertFalse(override.exists())
        self.assertIn(marker, (self.home / ".claude/CLAUDE.md").read_text(encoding="utf-8"))
        self.assertIn(marker, (self.home / ".gemini/AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual(self.build("linux", "all").operations, [])
        # Removing the overlay removes it cleanly from AGENTS.md as well.
        overlay.unlink()
        self.build("linux", "all").apply()
        self.assertNotIn("ACME-", codex_md.read_text(encoding="utf-8"))
        # A foreign AGENTS.override.md is left untouched.
        override.write_text("personal override\n", encoding="utf-8")
        self.build("linux", "codex").apply()
        self.assertEqual(override.read_text(encoding="utf-8"), "personal override\n")

    def test_interactive_conflict_resolution_skip_replace_and_cancel(self):
        from unittest import mock
        platform = "windows" if os.name == "nt" else "linux"
        self.build(platform, "claude").apply()
        claude_md = self.home / ".claude/CLAUDE.md"
        claude_md.write_text("local tweak\n", encoding="utf-8")
        # Skip preserves local content
        with mock.patch("builtins.input", return_value="k"):
            s = sync.Sync(self.home, platform, "claude", interactive=True)
            s.plan()
            self.assertIn(str(claude_md), s.skipped)
            s.apply()
        self.assertEqual(claude_md.read_text(encoding="utf-8"), "local tweak\n")
        # Replace overwrites with repo content (and keeps private backup)
        with mock.patch("builtins.input", return_value="r"):
            s = sync.Sync(self.home, platform, "claude", interactive=True)
            s.plan()
            backup = s.apply()
        self.assertIsNotNone(backup)
        self.assertIn("Generated by", claude_md.read_text(encoding="utf-8"))
        # Cancel raises ValueError without modifying target
        claude_md.write_text("local cancel\n", encoding="utf-8")
        with mock.patch("builtins.input", return_value="q"):
            with self.assertRaisesRegex(ValueError, "Conflict"):
                sync.Sync(self.home, platform, "claude", interactive=True).plan()
        self.assertEqual(claude_md.read_text(encoding="utf-8"), "local cancel\n")

        # Skipping a TOML conflict leaves the file AND managed.json entry intact.
        self.build(platform, "codex").apply()
        cfg = self.home / ".codex/config.toml"
        cfg_key = str(cfg.relative_to(self.home))
        original_toml = cfg.read_text(encoding="utf-8")
        cfg.write_text(original_toml.replace("engram", "custom-engram", 1), encoding="utf-8")
        before_state = sync.read_json(self.home / ".local/state/dotfiles/ai/managed.json").get(cfg_key)
        self.assertIsNotNone(before_state)
        with mock.patch("builtins.input", return_value="k"):
            s = sync.Sync(self.home, platform, "codex", interactive=True)
            s.plan()
            self.assertEqual(s.next_state.get(cfg_key), before_state)

    def test_engram_stdio_mcp_deploy_collision_and_rollback(self):
        expected_args = ["mcp", "--tools=core,mem_list_projects"]
        for platform in ("windows", "linux"):
            if platform == "linux" and os.name == "nt":
                continue
            with tempfile.TemporaryDirectory(prefix=f"ai sync engram {platform} ") as extra:
                home = Path(extra) / "home"
                home.mkdir()
                obj = sync.Sync(home, platform, "all")
                obj.plan()
                backup = obj.apply()

                claude_engram = sync.read_json(home / ".claude.json")["mcpServers"]["engram"]
                self.assertEqual(
                    claude_engram,
                    {"type": "stdio", "command": "engram", "args": expected_args},
                )
                codex_engram = sync.tomllib.loads(
                    (home / ".codex/config.toml").read_text(encoding="utf-8")
                )["mcp_servers"]["engram"]
                self.assertEqual(codex_engram, {"command": "engram", "args": expected_args})
                ag_engram = sync.read_json(home / ".gemini/config/mcp_config.json")["mcpServers"]["engram"]
                self.assertEqual(ag_engram, {"command": "engram", "args": expected_args})

                # Second plan is a no-op (idempotent).
                self.assertEqual(sync.Sync(home, platform, "all").plan(), [])

                # Modifying managed args fails closed on each client (matching HTTP MCP contract).
                claude_path = home / ".claude.json"
                claude_orig = claude_path.read_bytes()
                claude_doc = sync.read_json(claude_path)
                claude_doc["mcpServers"]["engram"]["args"] = ["mcp", "--tools=all"]
                claude_path.write_text(sync.json_text(claude_doc), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Different local connection: engram"):
                    sync.Sync(home, platform, "claude").plan()
                claude_path.write_bytes(claude_orig)

                codex_path = home / ".codex/config.toml"
                codex_orig = codex_path.read_bytes()
                codex_path.write_text(
                    codex_orig.decode("utf-8").replace("--tools=core,mem_list_projects", "--tools=all"),
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ValueError, "Different local connection: engram"):
                    sync.Sync(home, platform, "codex").plan()
                codex_path.write_bytes(codex_orig)

                ag_path = home / ".gemini/config/mcp_config.json"
                ag_orig = ag_path.read_bytes()
                ag_doc = sync.read_json(ag_path)
                ag_doc["mcpServers"]["engram"]["args"] = ["mcp", "--tools=all"]
                ag_path.write_text(sync.json_text(ag_doc), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Different local connection: engram"):
                    sync.Sync(home, platform, "antigravity").plan()
                ag_path.write_bytes(ag_orig)

                # Rollback restores all three configs to absent.
                sync.Sync(home, platform, "all").rollback(backup)
                self.assertFalse(claude_path.exists())
                self.assertFalse(codex_path.exists())
                self.assertFalse(ag_path.exists())

        # Pre-existing foreign engram entries fail closed in all three clients.
        with tempfile.TemporaryDirectory(prefix="ai sync engram collision ") as extra:
            home = Path(extra) / "home"
            (home / ".codex").mkdir(parents=True)
            (home / ".gemini/config").mkdir(parents=True)
            (home / ".claude.json").write_text(
                json.dumps({"mcpServers": {"engram": {"type": "stdio", "command": "/opt/engram", "args": ["mcp"]}}}),
                encoding="utf-8",
            )
            (home / ".codex/config.toml").write_text(
                '[mcp_servers.engram]\ncommand = "/opt/engram"\nargs = ["mcp"]\n',
                encoding="utf-8",
            )
            (home / ".gemini/config/mcp_config.json").write_text(
                json.dumps({"mcpServers": {"engram": {"command": "/opt/engram", "args": ["mcp"]}}}),
                encoding="utf-8",
            )
            for client in ("claude", "codex", "antigravity"):
                with self.assertRaisesRegex(ValueError, "Different local connection: engram"):
                    sync.Sync(home, "windows", client).plan()

    def test_local_rules_rejects_symlink_and_directory(self):
        overlay = self.home / ".config/dotfiles/ai-rules.local.md"
        overlay.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.build("windows", "claude")
        overlay.rmdir()
        if os.name != "nt":
            target = self.home / "outside-rules.md"
            target.write_text("secret\n", encoding="utf-8")
            overlay.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Linked local AI rules"):
                self.build("linux", "claude")

    def test_t3_secrets_deny_migrates_without_conflict(self):
        self.build("windows", "claude").apply()
        settings_path = self.home / ".claude/settings.json"
        settings = sync.read_json(settings_path)
        deny = settings["permissions"]["deny"]
        old_rule = "Read(~/.t3/userdata/secrets/**)"
        new_rule = "Read(~/.t3/userdata/secrets/*.bin)"
        deny.remove(new_rule)
        deny.append(old_rule)
        deny.remove("Read(~/.t3/service.env)")
        deny.remove("Edit(~/.t3/service.env)")
        old_matcher = ("^(Bash|PowerShell|Monitor|Workflow|Write|Edit|MultiEdit"
                       "|CronCreate|ScheduleWakeup|RemoteTrigger|SendMessage|mcp__.*)$")
        settings["hooks"]["PreToolUse"][0]["matcher"] = old_matcher
        settings_path.write_text(sync.json_text(settings), encoding="utf-8")

        state_path = self.home / ".local/state/dotfiles/ai/managed.json"
        state = sync.read_json(state_path)
        rel = str(Path(".claude/settings.json"))
        entries = state[rel]["entries"]
        entries.remove([["permissions", "deny"], new_rule])
        entries.append([["permissions", "deny"], old_rule])
        entries.remove([["permissions", "deny"], "Read(~/.t3/service.env)"])
        entries.remove([["permissions", "deny"], "Edit(~/.t3/service.env)"])
        for entry in entries:
            if entry[0] == ["hooks", "PreToolUse"] and entry[1].get("matcher") == sync.GUARD_MATCHER:
                entry[1]["matcher"] = old_matcher
        state_path.write_text(sync.json_text(state), encoding="utf-8")

        self.build("windows", "claude").apply()
        migrated_settings = sync.read_json(settings_path)
        migrated = migrated_settings["permissions"]["deny"]
        self.assertNotIn(old_rule, migrated)
        self.assertIn(new_rule, migrated)
        self.assertIn("Read(~/.t3/service.env)", migrated)
        self.assertIn("Edit(~/.t3/service.env)", migrated)
        pre_matchers = [entry["matcher"] for entry in migrated_settings["hooks"]["PreToolUse"]]
        self.assertIn(sync.GUARD_MATCHER, pre_matchers)
        self.assertNotIn(old_matcher, pre_matchers)
        self.assertEqual(self.build("windows", "claude").operations, [])


if __name__ == "__main__":
    unittest.main()
