#!/usr/bin/env python3
"""Tests for hybrid Noctalia plugin checks, offline inspection, and dotf repair flows."""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import pty
import select
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "noctalia_plugins.py"
SPEC = importlib.util.spec_from_file_location("noctalia_plugins_under_test", TOOL)
assert SPEC is not None and SPEC.loader is not None
NP = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = NP
SPEC.loader.exec_module(NP)


def _run_pty(
    cmd: list[str],
    steps: list[tuple[str, bytes]],
    *,
    env: dict[str, str],
    rows: int = 28,
    cols: int = 100,
    timeout: float = 8.0,
) -> tuple[int, str]:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def preexec() -> None:
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

    proc = subprocess.Popen(
        cmd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        preexec_fn=preexec,
        env=env,
    )
    os.close(slave)
    captured = bytearray()

    def read_once(wait_seconds: float) -> bool:
        ready, _, _ = select.select([master], [], [], wait_seconds)
        if not ready:
            return False
        try:
            chunk = os.read(master, 4096)
            if not chunk:
                return False
            captured.extend(chunk)
            return True
        except OSError:
            return False

    try:
        cursor = 0
        for expected, payload in steps:
            deadline = time.monotonic() + timeout
            while True:
                segment = NP.TUI.strip_ansi(captured[cursor:].decode("utf-8", errors="replace"))
                if expected in segment:
                    break
                if proc.poll() is not None and not read_once(0.05):
                    raise AssertionError(
                        f"Process exited ({proc.returncode}) before seeing {expected!r}; segment:\n{segment}"
                    )
                if time.monotonic() >= deadline:
                    raise AssertionError(f"Timed out waiting for {expected!r}; segment:\n{segment}")
                read_once(0.05)
            cursor = len(captured)
            os.write(master, payload)
        deadline = time.monotonic() + timeout
        while proc.poll() is None and time.monotonic() < deadline:
            read_once(0.05)
        while read_once(0.05):
            pass
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        os.close(master)
    return proc.returncode or 0, NP.TUI.strip_ansi(captured.decode("utf-8", errors="replace"))


class NoctaliaPluginsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.requirements = NP.load_plugin_requirements(ROOT)

    def test_compare_versions_semver_and_prerelease(self) -> None:
        self.assertEqual(NP.compare_versions("1.10.0", "1.4.0"), 1)
        self.assertEqual(NP.compare_versions("1.4.0", "1.10.0"), -1)
        self.assertEqual(NP.compare_versions("1.4.0", "1.4.0-beta.1"), 1)
        self.assertEqual(NP.compare_versions("1.4.0_beta.2", "1.4.0_beta.1"), 1)
        self.assertEqual(NP.compare_versions("1.4.0", "1.4.0"), 0)
        self.assertEqual(NP.compare_versions("1.4", "1.4.0"), 0)
        self.assertEqual(NP.compare_versions("1.7.9+x", "1.7.10"), -1)
        self.assertEqual(NP.compare_versions("1.7.9+build.1", "1.7.9"), 0)
        self.assertEqual(NP.compare_versions("1.0.3rc1", "1.0.3"), -1)
        self.assertEqual(NP.compare_versions("1.0.3rc2", "1.0.3rc10"), -1)
        with self.assertRaises(ValueError):
            NP.compare_versions("v0.1.0", "1.4.0")
        with self.assertRaises(ValueError):
            NP.compare_versions("2.٨", "1.4.0")

        spec = {"noctalia/notes": self.requirements["noctalia/notes"]}
        invalid_ver = NP.audit_plugins(
            spec,
            live_plugins={"noctalia/notes": {"id": "noctalia/notes", "source": "official", "version": "v0.1.0", "state": "enabled"}},
        )
        self.assertEqual(invalid_ver[0]["severity"], "fail")
        self.assertEqual(invalid_ver[0]["status"], "invalid_version")
        self.assertFalse(invalid_ver[0]["actionable"])

        unicode_ver = NP.audit_plugins(
            spec,
            live_plugins={"noctalia/notes": {"id": "noctalia/notes", "source": "official", "version": "2.٨", "state": "enabled"}},
        )
        self.assertEqual(unicode_ver[0]["severity"], "fail")
        self.assertEqual(unicode_ver[0]["status"], "invalid_version")

    def test_parse_plugin_list_handles_suffixes(self) -> None:
        raw = "\n".join(
            [
                "jamesfeeder/special-workspaces [community] 1.7.0 enabled",
                "blackbartblues/keymap [community] 1.5.2 disabled deprecated",
                "dotfiles/dev-pulse [local] 1.0.0 enabled requires dev-pulse-status",
                "ignored malformed line",
            ]
        )
        parsed = NP.parse_plugin_list(raw)
        self.assertEqual(parsed["jamesfeeder/special-workspaces"]["state"], "enabled")
        self.assertEqual(parsed["blackbartblues/keymap"]["state"], "disabled")
        self.assertEqual(parsed["blackbartblues/keymap"]["extra"], "deprecated")
        self.assertEqual(parsed["dotfiles/dev-pulse"]["source"], "local")
        self.assertEqual(parsed["dotfiles/dev-pulse"]["extra"], "requires dev-pulse-status")
        self.assertNotIn("ignored", parsed)

    def test_hybrid_audit_official_minimum_policy(self) -> None:
        spec = {"noctalia/notes": self.requirements["noctalia/notes"]}
        for version in ("1.0.3", "1.4.0", "1.10.0"):
            findings = NP.audit_plugins(
                spec,
                live_plugins={
                    "noctalia/notes": {"id": "noctalia/notes", "source": "official", "version": version, "state": "enabled"}
                },
            )
            self.assertEqual(findings[0]["severity"], "ok")
            self.assertIn(f">= 1.0.3", findings[0]["message"])

        old = NP.audit_plugins(
            spec,
            live_plugins={"noctalia/notes": {"id": "noctalia/notes", "source": "official", "version": "1.0.2", "state": "enabled"}},
        )
        self.assertEqual(old[0]["severity"], "fail")
        self.assertEqual(old[0]["status"], "below_minimum")

        disabled = NP.audit_plugins(
            spec,
            live_plugins={"noctalia/notes": {"id": "noctalia/notes", "source": "official", "version": "1.4.0", "state": "disabled"}},
        )
        self.assertEqual(disabled[0]["severity"], "fail")
        self.assertEqual(disabled[0]["status"], "disabled")
        self.assertTrue(disabled[0]["actionable"])
        self.assertIn("dotf plugins", disabled[0]["message"])

        missing = NP.audit_plugins(spec, live_plugins={})
        self.assertEqual(missing[0]["severity"], "fail")
        self.assertEqual(missing[0]["status"], "missing")

    def test_hybrid_audit_community_review_and_xdg_acceptance(self) -> None:
        spec = {"jamesfeeder/special-workspaces": self.requirements["jamesfeeder/special-workspaces"]}
        ok_base = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.7.0",
                    "state": "enabled",
                }
            },
        )
        self.assertEqual(ok_base[0]["severity"], "ok")

        updated = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.8.0",
                    "state": "enabled",
                }
            },
        )
        self.assertEqual(updated[0]["severity"], "warn")
        self.assertEqual(updated[0]["status"], "needs_review")
        self.assertTrue(updated[0]["actionable"])
        self.assertIn("1.7.0 -> 1.8.0", updated[0]["message"])
        self.assertIn("dotf plugins", updated[0]["message"])

        with tempfile.TemporaryDirectory() as tmp:
            state_home = Path(tmp) / "state"
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state_home)}):
                saved = NP.save_accepted_version("jamesfeeder/special-workspaces", "1.8.0", "community")
                self.assertEqual(saved, state_home / "dotfiles" / "noctalia-plugins.json")
                self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
                accepted, warning = NP.load_accepted_state()
                self.assertIsNone(warning)

            accepted_audit = NP.audit_plugins(
                spec,
                live_plugins={
                    "jamesfeeder/special-workspaces": {
                        "id": "jamesfeeder/special-workspaces",
                        "source": "community",
                        "version": "1.8.0",
                        "state": "enabled",
                    }
                },
                accepted_state=accepted,
            )
            self.assertEqual(accepted_audit[0]["severity"], "ok")
            self.assertIn("aceptado localmente", accepted_audit[0]["message"])

            next_update = NP.audit_plugins(
                spec,
                live_plugins={
                    "jamesfeeder/special-workspaces": {
                        "id": "jamesfeeder/special-workspaces",
                        "source": "community",
                        "version": "1.9.0",
                        "state": "enabled",
                    }
                },
                accepted_state=accepted,
            )
            self.assertEqual(next_update[0]["severity"], "warn")
            self.assertIn("1.8.0 -> 1.9.0", next_update[0]["message"])

            # Corrupt state warns without crashing audit.
            saved.write_text("{not-json", encoding="utf-8")
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state_home)}):
                corrupt_accepted, corrupt_warning = NP.load_accepted_state()
            self.assertEqual(corrupt_accepted, {})
            self.assertIsNotNone(corrupt_warning)
            corrupt_audit = NP.audit_plugins(
                spec,
                live_plugins={
                    "jamesfeeder/special-workspaces": {
                        "id": "jamesfeeder/special-workspaces",
                        "source": "community",
                        "version": "1.7.0",
                        "state": "enabled",
                    }
                },
                accepted_state=corrupt_accepted,
                state_warning=corrupt_warning,
            )
            self.assertEqual(corrupt_audit[0]["severity"], "warn")
            self.assertEqual(corrupt_audit[0]["id"], "_state")
            self.assertEqual(corrupt_audit[1]["severity"], "ok")

        # prev_ref chooses max(reviewed, accepted) instead of stale accepted version.
        newer_base_spec = {
            "jamesfeeder/special-workspaces": dict(
                self.requirements["jamesfeeder/special-workspaces"],
                reviewed="1.8.0",
            )
        }
        newer_drift = NP.audit_plugins(
            newer_base_spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.9.0",
                    "state": "enabled",
                }
            },
            accepted_state={"jamesfeeder/special-workspaces": {"version": "1.7.5", "source": "community"}},
        )
        self.assertIn("1.8.0 -> 1.9.0", newer_drift[0]["message"])

        # Disabled unreviewed version flags review instead of bare enable; disabled below minimum is non-actionable.
        disabled_unreviewed = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.9.0",
                    "state": "disabled",
                }
            },
        )
        self.assertEqual(disabled_unreviewed[0]["severity"], "fail")
        self.assertEqual(disabled_unreviewed[0]["status"], "disabled_needs_review")
        self.assertEqual(disabled_unreviewed[0]["action_kind"], "enable_and_review")
        self.assertIn("1.7.0 -> 1.9.0", disabled_unreviewed[0]["message"])

        disabled_below_min = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.3.9",
                    "state": "disabled",
                }
            },
        )
        self.assertEqual(disabled_below_min[0]["severity"], "fail")
        self.assertEqual(disabled_below_min[0]["status"], "below_minimum_disabled")
        self.assertFalse(disabled_below_min[0]["actionable"])

        # Disabled and below-minimum checks.
        disabled = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.7.0",
                    "state": "disabled",
                }
            },
        )
        self.assertEqual(disabled[0]["severity"], "fail")
        self.assertTrue(disabled[0]["actionable"])

        below_min = NP.audit_plugins(
            spec,
            live_plugins={
                "jamesfeeder/special-workspaces": {
                    "id": "jamesfeeder/special-workspaces",
                    "source": "community",
                    "version": "1.3.9",
                    "state": "enabled",
                }
            },
        )
        self.assertEqual(below_min[0]["severity"], "fail")
        self.assertEqual(below_min[0]["status"], "below_minimum")

        # accept CLI rejects below-minimum versions.
        with tempfile.TemporaryDirectory() as tmp:
            state_home = Path(tmp) / "state"
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir(parents=True)
            noctalia_stub = bin_dir / "noctalia"
            noctalia_stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo 'jamesfeeder/special-workspaces [community] 1.3.9 enabled'\n",
                encoding="utf-8",
            )
            noctalia_stub.chmod(0o755)
            res = subprocess.run(
                [sys.executable, str(TOOL), "accept", "jamesfeeder/special-workspaces", "--repo", str(ROOT)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", XDG_STATE_HOME=str(state_home), WAYLAND_DISPLAY="wayland-1"),
                check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("anterior al mínimo", res.stderr)
            self.assertFalse((state_home / "dotfiles" / "noctalia-plugins.json").exists())

            # Unwritable state path returns clean exit 1 without traceback.
            blocker = Path(tmp) / "not-a-dir"
            blocker.write_text("file", encoding="utf-8")
            noctalia_stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo 'jamesfeeder/special-workspaces [community] 1.8.0 enabled'\n",
                encoding="utf-8",
            )
            res_unwritable = subprocess.run(
                [sys.executable, str(TOOL), "accept", "jamesfeeder/special-workspaces", "--repo", str(ROOT)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", XDG_STATE_HOME=str(blocker), WAYLAND_DISPLAY="wayland-1"),
                check=False,
            )
            self.assertEqual(res_unwritable.returncode, 1)
            self.assertIn("No se pudo guardar la aceptación local", res_unwritable.stderr)
            self.assertNotIn("Traceback", res_unwritable.stderr)

            # Unicode digits in version fail cleanly without traceback in accept.
            noctalia_stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo 'jamesfeeder/special-workspaces [community] 2.٨ enabled'\n",
                encoding="utf-8",
            )
            res_unicode = subprocess.run(
                [sys.executable, str(TOOL), "accept", "jamesfeeder/special-workspaces", "--repo", str(ROOT)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", XDG_STATE_HOME=str(state_home), WAYLAND_DISPLAY="wayland-1"),
                check=False,
            )
            self.assertEqual(res_unicode.returncode, 1)
            self.assertIn("versión no válida", res_unicode.stderr)
            self.assertNotIn("Traceback", res_unicode.stderr)

            # Tainted OSC version is stripped from status/audit and rejected by accept.
            noctalia_stub.write_text(
                "#!/usr/bin/env bash\n"
                "printf 'jamesfeeder/special-workspaces [community] 1.8.0\\033]0;PWN\\007 enabled\\n'\n",
                encoding="utf-8",
            )
            tainted_env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", XDG_STATE_HOME=str(state_home), WAYLAND_DISPLAY="wayland-1")
            res_status = subprocess.run(
                [sys.executable, str(TOOL), "status", "--repo", str(ROOT)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tainted_env, check=False,
            )
            self.assertEqual(res_status.returncode, 0, res_status.stderr)
            self.assertNotIn("\x1b", res_status.stdout)
            self.assertNotIn("\x07", res_status.stdout)
            self.assertNotIn("PWN", res_status.stdout)
            res_audit = subprocess.run(
                [sys.executable, str(TOOL), "audit", "--repo", str(ROOT), "--format", "json"],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tainted_env, check=False,
            )
            self.assertEqual(res_audit.returncode, 0, res_audit.stderr)
            self.assertNotIn("\x1b", res_audit.stdout)
            self.assertNotIn("\x07", res_audit.stdout)
            self.assertNotIn("PWN", res_audit.stdout)
            tainted_entry = next(i for i in json.loads(res_audit.stdout) if i["id"] == "jamesfeeder/special-workspaces")
            self.assertEqual(tainted_entry["status"], "invalid_version")
            self.assertFalse(tainted_entry["actionable"])
            res_tainted_accept = subprocess.run(
                [sys.executable, str(TOOL), "accept", "jamesfeeder/special-workspaces", "--repo", str(ROOT)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=tainted_env, check=False,
            )
            self.assertEqual(res_tainted_accept.returncode, 1)
            self.assertIn("caracteres de control no válidos", res_tainted_accept.stderr)

    def test_hybrid_audit_local_policy(self) -> None:
        spec = {
            "noctalia/timer": self.requirements["noctalia/timer"],
            "noctalia/ai-hub": self.requirements["noctalia/ai-hub"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            data_home = Path(tmp) / "share"
            # Missing manifests: timer fails, optional ai-hub is info.
            missing = NP.audit_plugins(spec, live_plugins={}, data_home=data_home)
            by_id = {item["id"]: item for item in missing}
            self.assertEqual(by_id["noctalia/timer"]["severity"], "fail")
            self.assertEqual(by_id["noctalia/timer"]["status"], "not_deployed")
            self.assertEqual(by_id["noctalia/ai-hub"]["severity"], "info")
            self.assertEqual(by_id["noctalia/ai-hub"]["status"], "pending_deploy")

            # Deployed manifests.
            for name in ("timer", "ai-hub"):
                d = data_home / "noctalia" / "plugins" / name
                d.mkdir(parents=True)
                (d / "plugin.toml").write_text(f'id = "noctalia/{name}"\n', encoding="utf-8")

            ok_res = NP.audit_plugins(
                spec,
                live_plugins={
                    "noctalia/timer": {"id": "noctalia/timer", "source": "local", "version": "1.2.1", "state": "enabled"},
                    "noctalia/ai-hub": {"id": "noctalia/ai-hub", "source": "local", "version": "1.0.0", "state": "enabled"},
                },
                data_home=data_home,
            )
            self.assertTrue(all(item["severity"] == "ok" for item in ok_res))

            mismatch_res = NP.audit_plugins(
                spec,
                live_plugins={
                    "noctalia/timer": {"id": "noctalia/timer", "source": "official", "version": "1.2.1", "state": "enabled"},
                    "noctalia/ai-hub": {"id": "noctalia/ai-hub", "source": "local", "version": "1.0.0", "state": "disabled"},
                },
                data_home=data_home,
            )
            by_id = {item["id"]: item for item in mismatch_res}
            self.assertEqual(by_id["noctalia/timer"]["severity"], "fail")
            self.assertEqual(by_id["noctalia/timer"]["status"], "version_mismatch")
            self.assertEqual(by_id["noctalia/ai-hub"]["severity"], "fail")
            self.assertTrue(by_id["noctalia/ai-hub"]["actionable"])

            # Mismatched source/version while disabled reports version_mismatch, not bare enable.
            bad_disabled = NP.audit_plugins(
                {"noctalia/timer": self.requirements["noctalia/timer"]},
                live_plugins={
                    "noctalia/timer": {"id": "noctalia/timer", "source": "official", "version": "9.0.0", "state": "disabled"},
                },
                data_home=data_home,
            )
            self.assertEqual(bad_disabled[0]["severity"], "fail")
            self.assertEqual(bad_disabled[0]["status"], "version_mismatch")
            self.assertFalse(bad_disabled[0]["actionable"])

    def test_resolve_wayland_display_falls_back_to_systemd(self) -> None:
        fake_completed = subprocess.CompletedProcess(
            args=["systemctl", "--user", "show-environment"],
            returncode=0,
            stdout="HOME=/tmp/x\nWAYLAND_DISPLAY=wayland-9\n",
            stderr="",
        )
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(NP.shutil, "which", return_value="/usr/bin/systemctl"), \
                mock.patch.object(NP.subprocess, "run", return_value=fake_completed):
            self.assertEqual(NP.resolve_wayland_display(), "wayland-9")

    def test_inspect_plugin_changes_reads_manifest_and_offline_git_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_home = Path(tmp) / "state"
            mat_dir = state_home / "noctalia" / "plugins" / "materialized" / "community" / "special-workspaces"
            mat_dir.mkdir(parents=True)
            (mat_dir / "plugin.toml").write_text(
                'id = "jamesfeeder/special-workspaces"\n'
                'version = "1.8.0"\n'
                'plugin_api = 3\n'
                'dependencies = ["python3", "nonexistent-tool-xyz-999"]\n'
                '[[widget]]\n'
                'id = "special-workspaces"\n'
                '[[panel]]\n'
                'id = "panel"\n',
                encoding="utf-8",
            )
            repo_dir = state_home / "noctalia" / "plugins" / "sources" / "community" / "repo"
            plugin_dir = repo_dir / "special-workspaces"
            plugin_dir.mkdir(parents=True)
            git_env = dict(
                os.environ,
                GIT_AUTHOR_NAME="Test",
                GIT_AUTHOR_EMAIL="test@example.com",
                GIT_COMMITTER_NAME="Test",
                GIT_COMMITTER_EMAIL="test@example.com",
            )
            subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, env=git_env)
            (plugin_dir / "plugin.toml").write_text('version = "1.8.0"\n', encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, env=git_env)
            subprocess.run(["git", "-C", str(repo_dir), "commit", "-q", "-m", "feat: add toggle"], check=True, env=git_env)

            details = NP.inspect_plugin_changes(
                "jamesfeeder/special-workspaces",
                self.requirements["jamesfeeder/special-workspaces"],
                state_home=state_home,
            )
            self.assertEqual(details["version"], "1.8.0")
            self.assertEqual(details["plugin_api"], 3)
            self.assertEqual(details["widgets"], ["special-workspaces"])
            self.assertEqual(details["panels"], ["panel"])
            dep_map = {item["name"]: item["present"] for item in details["dependencies"]}
            self.assertTrue(dep_map["python3"])
            self.assertFalse(dep_map["nonexistent-tool-xyz-999"])
            self.assertTrue(any("feat: add toggle" in line for line in details["commits"]))

    def test_sanitize_terminal_text_and_empty_xdg_data_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_home = Path(tmp) / "state"
            mat_dir = state_home / "noctalia" / "plugins" / "materialized" / "community" / "special-workspaces"
            mat_dir.mkdir(parents=True)
            (mat_dir / "plugin.toml").write_text(
                'id = "jamesfeeder/special-workspaces"\n'
                'version = "1.8.0\\u001b[31m"\n'
                'plugin_api = 3\n'
                'dependencies = ["python3\\u001b]52;c;YWJj\\u0007"]\n'
                '[[widget]]\n'
                'id = "bad\\u001b[2Jwidget"\n'
                '[[panel]]\n'
                'id = "panel\\u009b31m"\n',
                encoding="utf-8",
            )
            repo_dir = state_home / "noctalia" / "plugins" / "sources" / "community" / "repo"
            plugin_dir = repo_dir / "special-workspaces"
            plugin_dir.mkdir(parents=True)
            git_env = dict(
                os.environ,
                GIT_AUTHOR_NAME="Test",
                GIT_AUTHOR_EMAIL="test@example.com",
                GIT_COMMITTER_NAME="Test",
                GIT_COMMITTER_EMAIL="test@example.com",
            )
            subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, env=git_env)
            (plugin_dir / "plugin.toml").write_text('version = "1.8.0"\n', encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, env=git_env)
            evil_subject = "feat: ok \x1b[2J \x1b]52;c;YWJj\x07 \x9b31m end"
            subprocess.run(["git", "-C", str(repo_dir), "commit", "-q", "-m", evil_subject], check=True, env=git_env)

            details = NP.inspect_plugin_changes(
                "jamesfeeder/special-workspaces",
                self.requirements["jamesfeeder/special-workspaces"],
                state_home=state_home,
            )
            self.assertEqual(details["version"], "1.8.0")
            self.assertEqual(details["widgets"], ["badwidget"])
            self.assertEqual(details["panels"], ["panel31m"])
            self.assertEqual(details["dependencies"], [{"name": "python3", "present": False}])
            self.assertTrue(details["commits"])
            for commit in details["commits"]:
                self.assertNotIn("\x1b", commit)
                self.assertNotIn("\x07", commit)
                self.assertNotIn("\x9b", commit)
                self.assertNotIn("YWJj", commit)

        # Empty XDG_DATA_HOME falls back to ~/.local/share instead of Path('.').
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            timer_dir = fake_home / ".local" / "share" / "noctalia" / "plugins" / "timer"
            timer_dir.mkdir(parents=True)
            (timer_dir / "plugin.toml").write_text('id = "noctalia/timer"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOME": str(fake_home), "XDG_DATA_HOME": ""}):
                res = NP.audit_plugins(
                    {"noctalia/timer": self.requirements["noctalia/timer"]},
                    live_plugins={"noctalia/timer": {"id": "noctalia/timer", "source": "local", "version": "1.2.1", "state": "enabled"}},
                )
            self.assertEqual(res[0]["severity"], "ok")

    def test_status_pipe_omits_ansi_and_review_all_continues_after_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            state_dir = root / "state"
            data_dir = root / "share"
            bin_dir.mkdir(parents=True)
            for name in ("timer", "ai-hub"):
                d = data_dir / "noctalia" / "plugins" / name
                d.mkdir(parents=True)
                (d / "plugin.toml").write_text(f'id = "noctalia/{name}"\n', encoding="utf-8")
            (bin_dir / "noctalia").write_text(
                "#!/usr/bin/env bash\n"
                "if [[ \"$*\" == 'msg plugins list' ]]; then\n"
                "  cat <<'OUT'\n"
                "jamesfeeder/special-workspaces [community] 1.9.0 enabled\n"
                "noctalia/notes [official] 1.4.0 enabled\n"
                "noctalia/timer [local] 1.2.1 enabled\n"
                "noctalia/ai-hub [local] 1.0.0 enabled\n"
                "OUT\n"
                "  exit 0\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            (bin_dir / "noctalia").chmod(0o755)
            env = dict(
                os.environ,
                XDG_STATE_HOME=str(state_dir),
                XDG_DATA_HOME=str(data_dir),
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                WAYLAND_DISPLAY="wayland-1",
                TERM="xterm-256color",
            )
            env.pop("NO_COLOR", None)

            # Piped status omits ANSI escapes even without NO_COLOR.
            piped = subprocess.run(
                [sys.executable, str(TOOL), "status", "--repo", str(ROOT)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(piped.returncode, 0, piped.stderr)
            self.assertNotIn("\x1b[", piped.stdout)

            # Skipping the actionable plugin in `review --all` still reaches the full plugin menu.
            rc, plain = _run_pty(
                [sys.executable, str(TOOL), "review", "--all", "--repo", str(ROOT)],
                [
                    ("Omitir por ahora", b"o"),
                    ("Plugins de Noctalia gestionados", b"v"),
                ],
                env=env,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("Plugins de Noctalia gestionados", plain)

    def test_doctor_reports_audit_failure_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_repo = root / "repo"
            scripts_dir = fake_repo / "scripts"
            scripts_dir.mkdir(parents=True)
            failing_audit = scripts_dir / "noctalia_plugins.py"
            failing_audit.write_text(
                "import sys\nprint('Traceback detail: boom', file=sys.stderr)\nsys.exit(1)\n",
                encoding="utf-8",
            )
            snippet = (
                "set -uo pipefail\n"
                f"repo_root={str(fake_repo)!r}\n"
                "ok() { printf '✓ %s\\n' \"$1\"; }\n"
                "info() { printf '· %s\\n' \"$1\"; }\n"
                "warn() { printf '! %s\\n' \"$1\"; }\n"
                "fail() { printf '✗ %s\\n' \"$1\"; }\n"
                "local_dummy() {\n"
                "  local plugins_output status_kind message reason\n"
            )
            doctor_lines = (ROOT / "scripts" / "doctor.sh").read_text(encoding="utf-8").splitlines()
            start = next(i for i, line in enumerate(doctor_lines) if 'local reason' in line)
            end = next(i for i in range(start, len(doctor_lines)) if doctor_lines[i].strip() == "}")
            body = "\n".join(doctor_lines[start:end])
            script = snippet + body + "\n}\nlocal_dummy\n"
            res = subprocess.run(
                ["bash", "-c", script],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("No se pudo consultar plugins Noctalia activos (Traceback detail: boom)", res.stdout)

    def test_pty_dotf_doctor_guided_repair_accepts_plugin_without_touching_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            scripts_dir = repo / "scripts"
            bin_dir = root / "bin"
            cfg_dir = root / "config" / "dotfiles"
            state_dir = root / "state"
            data_dir = root / "share"
            home_dir = root / "home"
            for d in (scripts_dir, bin_dir, cfg_dir, state_dir, data_dir, home_dir):
                d.mkdir(parents=True, exist_ok=True)
            (repo / "justfile").write_text("", encoding="utf-8")
            (repo / "dotfiles.toml").write_text((ROOT / "dotfiles.toml").read_text(encoding="utf-8"), encoding="utf-8")
            (cfg_dir / "repo").write_text(f"{repo}\n", encoding="utf-8")

            for mod in ("dotf_tui.py", "dotfiles_host.py", "noctalia_plugins.py"):
                os.symlink(ROOT / "scripts" / mod, scripts_dir / mod)

            # Deployed local manifests.
            for name in ("timer", "ai-hub"):
                d = data_dir / "noctalia" / "plugins" / name
                d.mkdir(parents=True)
                (d / "plugin.toml").write_text(f'id = "noctalia/{name}"\n', encoding="utf-8")

            # Fake noctalia returning special-workspaces 1.8.0.
            (bin_dir / "noctalia").write_text(
                "#!/usr/bin/env bash\n"
                "if [[ \"$*\" == 'msg plugins list' ]]; then\n"
                "  cat <<'OUT'\n"
                "jamesfeeder/special-workspaces [community] 1.8.0 enabled\n"
                "noctalia/notes [official] 1.4.0 enabled\n"
                "noctalia/timer [local] 1.2.1 enabled\n"
                "noctalia/ai-hub [local] 1.0.0 enabled\n"
                "OUT\n"
                "  exit 0\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            (bin_dir / "noctalia").chmod(0o755)

            (bin_dir / "just").write_text(
                "#!/usr/bin/env bash\n"
                "printf 'stub-just %s\\n' \"$*\"\n",
                encoding="utf-8",
            )
            (bin_dir / "just").chmod(0o755)

            doctor_log = root / "doctor.log"
            (scripts_dir / "doctor.sh").write_text(
                "#!/usr/bin/env bash\n"
                f"echo run >> {str(doctor_log)!r}\n"
                f"out=$(python3 {str(scripts_dir / 'noctalia_plugins.py')!r} audit --repo {str(repo)!r} --format doctor)\n"
                "while IFS=$'\\t' read -r kind msg; do\n"
                "  case \"$kind\" in\n"
                "    ok) printf '✓ %s\\n' \"$msg\" ;;\n"
                "    warn) printf '! %s\\n' \"$msg\" ;;\n"
                "    fail) printf '✗ %s\\n' \"$msg\" ;;\n"
                "    info) printf '· %s\\n' \"$msg\" ;;\n"
                "  esac\n"
                "done <<<\"$out\"\n"
                "printf '! Timers Restic no activados pese a existir credencial (dotf system o just apply-user-timers)\\n'\n",
                encoding="utf-8",
            )
            (scripts_dir / "doctor.sh").chmod(0o755)

            env = dict(
                os.environ,
                HOME=str(home_dir),
                XDG_CONFIG_HOME=str(root / "config"),
                XDG_STATE_HOME=str(state_dir),
                XDG_DATA_HOME=str(data_dir),
                PATH=f"{bin_dir}:{os.environ.get('PATH', '')}",
                WAYLAND_DISPLAY="wayland-1",
                TERM="xterm-256color",
            )
            env.pop("NO_COLOR", None)

            rc, plain = _run_pty(
                [str(ROOT / "home" / "dot_local" / "bin" / "executable_dotf"), "doctor"],
                [
                    ("¿Abrir asistente guiado para resolver estas incidencias?", b"s"),
                    ("Aceptar versión 1.8.0", b"a"),
                    ("¿Activar timers Restic ahora?", b"n"),
                ],
                env=env,
            )
            self.assertEqual(rc, 0, plain)
            accepted_file = state_dir / "dotfiles" / "noctalia-plugins.json"
            self.assertTrue(accepted_file.is_file(), plain)
            data = json.loads(accepted_file.read_text(encoding="utf-8"))
            self.assertEqual(data["accepted"]["jamesfeeder/special-workspaces"]["version"], "1.8.0")
            self.assertEqual(stat.S_IMODE(accepted_file.stat().st_mode), 0o600)
            self.assertEqual(len(doctor_log.read_text(encoding="utf-8").splitlines()), 2)
            self.assertIn("aceptado localmente", plain)

            # Non-interactive invocation never prompts and exits cleanly.
            status_res = subprocess.run(
                [str(ROOT / "home" / "dot_local" / "bin" / "executable_dotf"), "plugins", "status"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=dict(env, NO_COLOR="1"),
                check=False,
            )
            self.assertEqual(status_res.returncode, 0, status_res.stderr)
            self.assertIn("1.8.0 (local)", status_res.stdout)


if __name__ == "__main__":
    unittest.main()
