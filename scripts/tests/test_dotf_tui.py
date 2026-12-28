#!/usr/bin/env python3
"""Unit tests for shared dotf_tui widgets, mnemonics, formatting, and dashboard views."""
from __future__ import annotations

import fcntl
import importlib.util
import io
import os
import pty
import re
import select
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
TOOL = ROOT / "scripts" / "dotf_tui.py"
SPEC = importlib.util.spec_from_file_location("dotf_tui_under_test", TOOL)
assert SPEC is not None and SPEC.loader is not None
TUI = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = TUI
SPEC.loader.exec_module(TUI)


def _keys(seq: list[str]):
    it = iter(seq)
    return lambda _fd: next(it)


def _run_pty(
    cmd: list[str],
    steps: list[tuple[str, bytes]],
    *,
    env: dict[str, str] | None = None,
    rows: int = 24,
    cols: int = 100,
    timeout: float = 8.0,
) -> tuple[int, str, str]:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def preexec() -> None:
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

    proc_env = dict(os.environ if env is None else env)
    proc_env.setdefault("TERM", "xterm-256color")
    proc_env.pop("NO_COLOR", None)
    proc_env.pop("DOTF_ASCII", None)
    proc = subprocess.Popen(
        cmd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        preexec_fn=preexec,
        env=proc_env,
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
                segment = TUI.strip_ansi(captured[cursor:].decode("utf-8", errors="replace"))
                if expected in segment:
                    break
                if proc.poll() is not None and not read_once(0.05):
                    raise AssertionError(
                        f"Process exited ({proc.returncode}) before seeing {expected!r}; "
                        f"segment:\n{segment}"
                    )
                if time.monotonic() >= deadline:
                    raise AssertionError(
                        f"Timed out waiting for {expected!r}; segment:\n{segment}"
                    )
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
    text = captured.decode("utf-8", errors="replace")
    return proc.returncode or 0, text, TUI.strip_ansi(text)


class DotfTuiTest(unittest.TestCase):
    def test_highlight_mnemonic_word_start_mid_word_and_accents(self) -> None:
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False):
            os.environ.pop("NO_COLOR", None)
            word_start = TUI.highlight_mnemonic("Update all", "u", "\033[1m", "\033[1;4;33m")
            self.assertEqual(word_start, "\033[1;4;33mU\033[0m\033[1mpdate all\033[0m")

            mid_word = TUI.highlight_mnemonic("System extras", "x", "\033[1;37m", "\033[1;4;33m")
            self.assertEqual(mid_word, "\033[1;37mSystem e\033[0m\033[1;4;33mx\033[0m\033[1;37mtras\033[0m")

            snapper = TUI.highlight_mnemonic("snapper", "n", "", "\033[1;4;33m")
            self.assertEqual(snapper, "s\033[1;4;33mn\033[0mapper")

            accent = TUI.highlight_mnemonic("Éclair", "e", "", "\033[1;4;33m")
            self.assertEqual(accent, "\033[1;4;33mÉ\033[0mclair")

            missing = TUI.highlight_mnemonic("Quit", "z", "", "\033[1;4;33m")
            self.assertEqual(missing, "Quit")

    def test_no_color_disables_ansi_across_helpers(self) -> None:
        with mock.patch.dict(os.environ, {"NO_COLOR": "1", "TERM": "xterm-256color"}):
            self.assertEqual(TUI.gum_theme_env(), {})
            self.assertEqual(TUI.highlight_mnemonic("Update", "u", "\033[1m", "\033[1;4;33m"), "Update")
            self.assertEqual(TUI.format_diff_text("@@ -1 +1 @@\n-old\n+new\n"), "@@ -1 +1 @@\n-old\n+new\n")
            self.assertEqual(TUI.format_doctor_text("✓ ok\n! warn\n✗ fail\n"), "✓ ok\n! warn\n✗ fail\n")
            dash = TUI.render_dashboard(
                {
                    "repo_display": "~/.dotfiles",
                    "branch": "main",
                    "dirty_count": 0,
                    "chezmoi_pending": 0,
                    "configured": True,
                    "bundles": ["backup"],
                    "ai_clients": "claude,antigravity",
                },
                width=80,
            )
            self.assertEqual(dash, TUI.strip_ansi(dash))
            self.assertIn("dotf", dash)
            self.assertIn("backup", dash)

    def test_assign_unique_keys_handles_preferred_and_future_bundles(self) -> None:
        pairs = [
            ("gaming-core", "gaming-core"),
            ("gaming-launchers", "gaming-launchers"),
            ("gaming-extra", "gaming-extra"),
            ("backup", "backup"),
            ("btrfs-lab", "btrfs-lab"),
        ]
        preferred = {"gaming-core": "g", "gaming-launchers": "l", "backup": "b"}
        keys = TUI.assign_unique_keys(pairs, preferred=preferred)
        self.assertEqual(keys[:2], ["g", "l"])
        self.assertEqual(keys[3], "b")
        self.assertEqual(len(keys), len(set(keys)))
        for k in keys:
            self.assertEqual(len(k), 1)

    def test_choose_single_key_arrows_jk_and_cancel(self) -> None:
        items = [
            TUI.MenuItem("u", "up", "Update all", "pull + apply"),
            TUI.MenuItem("d", "diff", "Diff & pending", "changes"),
            TUI.MenuItem("j", "journal", "Journal", "logs"),
        ]
        # Direct uppercase hotkey selects immediately.
        buf = io.StringIO()
        self.assertEqual(TUI.choose(items, header="Menu", stream=buf, key_reader=_keys(["D"])), "diff")

        # Assigned 'j' selects the item instead of moving down.
        self.assertEqual(TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["j"])), "journal")

        # Down arrow wraps or moves and Enter confirms.
        self.assertEqual(TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["down", "enter"])), "diff")
        self.assertEqual(TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["up", "enter"])), "journal")

        # Unassigned j/k navigate.
        simple = [
            TUI.MenuItem("a", "one", "One"),
            TUI.MenuItem("b", "two", "Two"),
        ]
        self.assertEqual(TUI.choose(simple, stream=io.StringIO(), key_reader=_keys(["j", "enter"])), "two")

        # Cancel paths.
        self.assertIsNone(TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["esc"])))
        self.assertIsNone(TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["ctrl_c"])))
        self.assertIsNone(TUI.choose(items, allow_back_keys=True, stream=io.StringIO(), key_reader=_keys(["backspace"])))

        # Duplicate keys fail fast.
        with self.assertRaises(ValueError):
            TUI.choose(
                [TUI.MenuItem("a", "1", "One"), TUI.MenuItem("A", "2", "Two")],
                stream=io.StringIO(),
                key_reader=_keys(["esc"]),
            )

    def test_choose_truncates_safely_in_narrow_terminal(self) -> None:
        items = [
            TUI.MenuItem(
                "x",
                "sys",
                "Very long system extras label",
                "description long enough to force truncation inside a narrow terminal window",
                icon="󰒋",
            )
        ]
        buf = io.StringIO()
        with mock.patch.object(TUI, "_terminal_width", return_value=50), \
                mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            chosen = TUI.choose(items, header="Main actions", stream=buf, key_reader=_keys(["esc"]))
        self.assertIsNone(chosen)
        for line in buf.getvalue().splitlines():
            self.assertLessEqual(TUI.display_width(line), 50, msg=f"Line too wide: {TUI.strip_ansi(line)!r}")

    def test_confirm_hotkeys_toggle_and_underlined_labels(self) -> None:
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            self.assertTrue(TUI.confirm("Apply?", default=False, stream=buf, key_reader=_keys(["y"])))
            rendered = buf.getvalue()
            self.assertIn("\033[1;4;33mY\033[0m", rendered)
            self.assertIn("\033[1;4;7;31mN\033[0m", rendered)

        self.assertTrue(TUI.confirm("Apply?", default=False, stream=io.StringIO(), key_reader=_keys(["Y"])))
        self.assertFalse(TUI.confirm("Apply?", default=True, stream=io.StringIO(), key_reader=_keys(["n"])))
        self.assertFalse(TUI.confirm("Apply?", default=False, stream=io.StringIO(), key_reader=_keys(["s", "n"])))
        self.assertTrue(TUI.confirm("Apply?", default=False, stream=io.StringIO(), key_reader=_keys(["right", "enter"])))
        self.assertIsNone(TUI.confirm("Apply?", default=False, stream=io.StringIO(), key_reader=_keys(["esc"])))

    def test_dashboard_does_not_wrap_lines_with_long_paths_and_bundles(self) -> None:
        status = {
            "repo_display": "~/.t3/worktrees/.dotfiles/t3-781432dc-da69eb6e7ae8c2df",
            "branch": "feat/improve-dotf-tui",
            "dirty_count": 5,
            "chezmoi_pending": 0,
            "configured": True,
            "bundles": ["gaming-core", "gaming-launchers", "gaming-tools", "backup", "local-ai"],
            "ai_clients": "claude,antigravity",
        }
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            for width in (80, 88, 100):
                dash = TUI.render_dashboard(status, width=width)
                lines = dash.splitlines()
                if TUI._gum_available():
                    self.assertEqual(len(lines), 6, msg=f"Unexpected wrapped dashboard at {width}:\n{dash}")
                for line in lines:
                    self.assertLessEqual(
                        TUI.display_width(line),
                        width,
                        msg=f"Dashboard line too wide at {width}: {TUI.strip_ansi(line)!r}",
                    )

    def test_multiselect_hotkey_space_order_and_cancel(self) -> None:
        items = [
            TUI.MenuItem("g", "gaming-core", "gaming-core", "games"),
            TUI.MenuItem("b", "backup", "backup", "restic"),
            TUI.MenuItem("a", "local-ai", "local-ai", "whisper"),
        ]
        # Toggle 'a' via hotkey, 'g' via hotkey, then 'b' via move+space -> returns in original order.
        result = TUI.multiselect(
            items,
            selected=("gaming-core",),
            stream=io.StringIO(),
            key_reader=_keys(["a", "g", "down", "space", "enter"]),
        )
        self.assertEqual(result, ["backup", "local-ai"])
        self.assertIsNone(TUI.multiselect(items, stream=io.StringIO(), key_reader=_keys(["esc"])))

    def test_formatters_and_packages_table(self) -> None:
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            diff = TUI.format_diff_text("diff --git a/a b/a\n@@ -1 +1 @@\n-old\n+new\n")
            self.assertIn("\033[1;34mdiff --git", diff)
            self.assertIn("\033[36m@@", diff)
            self.assertIn("\033[31m-old", diff)
            self.assertIn("\033[32m+new", diff)

            doctor = TUI.format_doctor_text("✓ ok\n! warn\n✗ err\n· info\n")
            self.assertIn("\033[32m✓\033[0m ok", doctor)
            self.assertIn("\033[1;33m!\033[0m warn", doctor)
            self.assertIn("\033[1;31m✗\033[0m err", doctor)
            self.assertIn("\033[90m· info\033[0m", doctor)

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "dotfiles"
            cfg.mkdir(parents=True)
            (cfg / "host.toml").write_text('schema = 1\nbundles = ["backup"]\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp, "NO_COLOR": "1"}):
                table = TUI.render_packages_table(ROOT)
            self.assertIn("gum", table)
            self.assertIn("restic", table)
            self.assertIn("flatpak:flathub", table)
            self.assertNotIn("steam", table)

    def test_color_preserved_in_captured_gum_outputs(self) -> None:
        status = {
            "repo_display": "~/.dotfiles",
            "branch": "main",
            "dirty_count": 0,
            "chezmoi_pending": 0,
            "configured": True,
            "bundles": ["backup"],
            "ai_clients": "claude,antigravity",
        }
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            os.environ.pop("DOTF_ASCII", None)
            dash = TUI.render_dashboard(status, width=88)
            section = TUI.render_section("System extras", "Changes with confirmation", width=80)
            self.assertIn("\033[", dash)
            self.assertIn("\033[", section)
            if TUI._gum_available():
                table = TUI.render_packages_table(ROOT)
                self.assertIn("\033[", table)

    def test_narrow_width_limits_for_dashboard_section_and_summary(self) -> None:
        status = {
            "repo_display": "~/.t3/worktrees/.dotfiles/t3-781432dc-da69eb6e7ae8c2df",
            "branch": "feat/improve-dotf-tui",
            "dirty_count": 5,
            "chezmoi_pending": 12,
            "configured": True,
            "bundles": [
                "gaming-core",
                "gaming-launchers",
                "gaming-tools",
                "backup",
                "local-ai",
                "productivity-extra",
            ],
            "ai_clients": "claude,antigravity",
        }
        summary_rows = [
            ("Bundles", ", ".join(status["bundles"])),
            ("Keyboard", "es,us"),
            ("Noctalia", "40.4168, -3.7038 (07:30–20:30)"),
            ("Recorder", "1920x1080 @ 60 fps"),
            ("Displays", "2"),
            ("File", "/home/user/.config/dotfiles/host.toml"),
        ]
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            for width in (32, 50):
                for output in (
                    TUI.render_dashboard(status, width=width),
                    TUI.render_section("Very long host configuration title", "Very long test subtitle text", width=width),
                    TUI.render_summary_card("Configuration saved", summary_rows, width=width),
                ):
                    for line in output.splitlines():
                        self.assertLessEqual(
                            TUI.display_width(line),
                            width,
                            msg=f"Overflow at width={width}: {TUI.strip_ansi(line)!r}",
                        )

    def test_formatters_survive_invalid_utf8_bytes(self) -> None:
        env = dict(os.environ, NO_COLOR="1")
        diff_res = subprocess.run(
            [sys.executable, str(TOOL), "format-diff"],
            input=b"-caf\xe9\n+caf\xe9!\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            check=False,
        )
        self.assertEqual(diff_res.returncode, 0, diff_res.stderr.decode(errors="replace"))
        self.assertEqual(diff_res.stdout, b"-caf\xe9\n+caf\xe9!\n")

        doc_res = subprocess.run(
            [sys.executable, str(TOOL), "format-doctor"],
            input=b"\xe2\x9c\x93 caf\xe9\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            check=False,
        )
        self.assertEqual(doc_res.returncode, 0, doc_res.stderr.decode(errors="replace"))
        self.assertEqual(doc_res.stdout, b"\xe2\x9c\x93 caf\xe9\n")

    def test_gum_theme_parity_with_executable_dotf(self) -> None:
        script_text = (ROOT / "home" / "dot_local" / "bin" / "executable_dotf").read_text(encoding="utf-8")
        exports = dict(re.findall(r'^\s*export (GUM_[A-Z0-9_]+)="([^"]+)"', script_text, flags=re.M))
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            self.assertEqual(exports, TUI.gum_theme_env())

    def test_raw_terminal_accepts_readonly_stdin_fd(self) -> None:
        master, slave = pty.openpty()
        ro_fd = os.open(os.ttyname(slave), os.O_RDONLY | os.O_NOCTTY)
        out_buf = io.StringIO()
        try:
            with TUI.raw_terminal(ro_fd, out_buf):
                pass
        finally:
            os.close(ro_fd)
            os.close(slave)
            os.close(master)

    def test_pty_typeahead_is_flushed_before_choose(self) -> None:
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

        def preexec() -> None:
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        code = (
            "import sys, time; time.sleep(0.25); "
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
            "import dotf_tui as t; "
            "res = t.choose([t.MenuItem('u', 'up', 'Update'), t.MenuItem('d', 'diff', 'Diff')]); "
            "print(res or 'NONE')"
        )
        env = dict(os.environ, TERM="xterm-256color")
        env.pop("NO_COLOR", None)
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=slave,
            preexec_fn=preexec,
            env=env,
        )
        os.close(slave)
        try:
            # Type 'd' before raw_terminal starts; it must be flushed and ignored.
            os.write(master, b"d")
            time.sleep(0.5)
            os.write(master, b"u")
            out, _ = proc.communicate(timeout=5)
        finally:
            os.close(master)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out.decode().strip(), "up")

    def test_malformed_host_toml_does_not_crash_dashboard(self) -> None:
        cases = (
            b"schema = 1\ninput = 3\n",
            b"schema = 1\nbundles = 3\n",
            b"schema = 1\n[input]\nkeyboard_layouts = 42\n",
            b"\xff\xfeinvalid-utf8",
        )
        for payload in cases:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = Path(tmp) / "dotfiles"
                cfg.mkdir(parents=True)
                (cfg / "host.toml").write_bytes(payload)
                with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp, "NO_COLOR": "1"}):
                    configured, bundles, layouts = TUI._read_host_toml()
                self.assertEqual(layouts, [])
                if payload == b"\xff\xfeinvalid-utf8":
                    self.assertFalse(configured)
                    self.assertEqual(bundles, [])
                else:
                    self.assertTrue(configured)
                    self.assertEqual(bundles, [])

    def _make_stub_dotf_env(
        self,
        root: Path,
        host_rc: int = 0,
    ) -> tuple[list[str], dict[str, str], Path, Path, Path]:
        repo = root / "repo"
        bin_dir = root / "bin"
        cfg_dir = root / "config" / "dotfiles"
        state_dir = root / "state"
        scripts_dir = repo / "scripts"
        for d in (bin_dir, cfg_dir, state_dir, scripts_dir):
            d.mkdir(parents=True, exist_ok=True)
        (repo / "justfile").write_text("", encoding="utf-8")
        (repo / "packages.csv").write_text("base,dev,gum,native\n", encoding="utf-8")
        (repo / "flatpaks.csv").write_text("", encoding="utf-8")
        (cfg_dir / "repo").write_text(f"{repo}\n", encoding="utf-8")
        os.symlink(TOOL, scripts_dir / "dotf_tui.py")
        host_log = root / "host.log"
        (scripts_dir / "dotfiles_host.py").write_text(
            f"from pathlib import Path\nimport sys\n"
            f"Path({str(host_log)!r}).write_text(' '.join(sys.argv[1:]) + '\\n', encoding='utf-8')\n"
            f"sys.exit({host_rc})\n",
            encoding="utf-8",
        )
        (scripts_dir / "doctor.sh").write_text("#!/usr/bin/env bash\necho '✓ ok'\n", encoding="utf-8")
        os.chmod(scripts_dir / "doctor.sh", 0o755)

        just_log = root / "just.log"
        chezmoi_log = root / "chezmoi.log"
        (bin_dir / "just").write_text(
            f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {str(just_log)!r}\n",
            encoding="utf-8",
        )
        os.chmod(bin_dir / "just", 0o755)
        (bin_dir / "chezmoi").write_text(
            f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {str(chezmoi_log)!r}\n",
            encoding="utf-8",
        )
        os.chmod(bin_dir / "chezmoi", 0o755)

        env = dict(os.environ)
        env.update(
            {
                "HOME": str(root / "home"),
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_STATE_HOME": str(state_dir),
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "DOTFILES_AI_CLIENTS": "claude",
                "TERM": "xterm-256color",
            }
        )
        (root / "home").mkdir(exist_ok=True)
        return [str(ROOT / "home" / "dot_local" / "bin" / "executable_dotf")], env, just_log, chezmoi_log, host_log

    def test_pty_dotf_system_check_sddm_and_configure_cancel_and_50_cols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd, env, just_log, _chezmoi_log, _host_log = self._make_stub_dotf_env(root, host_rc=0)
            rc, _raw, plain = _run_pty(
                cmd,
                [
                    ("Esc quit", b"s"),
                    ("Esc back", b"c"),
                    ("Esc back", b"s"),
                    ("Press any key", b" "),
                    ("Esc back", b"b"),
                    ("Esc quit", b"q"),
                ],
                env=env,
                rows=24,
                cols=90,
            )
            self.assertEqual(rc, 0, plain)
            self.assertTrue(just_log.is_file(), f"just was never invoked; screen:\n{plain}")
            self.assertIn("check-system sddm", just_log.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd, env, _just_log, chezmoi_log, host_log = self._make_stub_dotf_env(root, host_rc=1)
            rc, _raw, plain = _run_pty(
                cmd,
                [
                    ("Esc quit", b"c"),
                    ("Press any key", b" "),
                    ("Esc quit", b"q"),
                ],
                env=env,
                rows=24,
                cols=90,
            )
            self.assertEqual(rc, 0, plain)
            self.assertTrue(host_log.is_file(), f"dotfiles_host.py stub was never invoked; screen:\n{plain}")
            self.assertIn("configure", host_log.read_text(encoding="utf-8"))
            chezmoi_calls = chezmoi_log.read_text(encoding="utf-8") if chezmoi_log.is_file() else ""
            self.assertNotIn("init", chezmoi_calls)
            self.assertNotIn("Apply the new configuration now?", plain)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd, env, _just_log, _chezmoi_log, _host_log = self._make_stub_dotf_env(root, host_rc=0)
            rc, raw, _plain = _run_pty(cmd, [("↑/↓ move", b"q")], env=env, rows=24, cols=50)
            self.assertEqual(rc, 0)
            cleaned = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw)
            cleaned = cleaned.replace("\r", "")
            for line in cleaned.splitlines():
                self.assertLessEqual(
                    TUI.display_width(line),
                    50,
                    msg=f"PTY 50-col overflow: {line!r}",
                )


if __name__ == "__main__":
    unittest.main()
