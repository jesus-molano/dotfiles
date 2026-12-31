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
    reply_terminal_queries: bool = False,
) -> tuple[int, str, str]:
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def preexec() -> None:
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

    proc_env = dict(os.environ if env is None else env)
    if env is None and proc_env.get("TERM") in (None, "", "dumb"):
        proc_env["TERM"] = "xterm-256color"
    else:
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
    query_cursor = 0

    def handle_queries() -> None:
        nonlocal query_cursor
        if not reply_terminal_queries:
            return
        while True:
            osc_idx = captured.find(b"\x1b]11;?", query_cursor)
            dsr_idx = captured.find(b"\x1b[6n", query_cursor)
            candidates = [i for i in (osc_idx, dsr_idx) if i != -1]
            if not candidates:
                break
            idx = min(candidates)
            if idx == osc_idx:
                end_idx = idx + len(b"\x1b]11;?")
                if captured[end_idx : end_idx + 2] == b"\x1b\\":
                    end_idx += 2
                elif captured[end_idx : end_idx + 1] == b"\x07":
                    end_idx += 1
                os.write(master, b"\x1b]11;rgb:1111/1111/1111\x1b\\")
                query_cursor = end_idx
            else:
                os.write(master, b"\x1b[1;1R")
                query_cursor = idx + len(b"\x1b[6n")

    def read_once(wait_seconds: float) -> bool:
        ready, _, _ = select.select([master], [], [], wait_seconds)
        if not ready:
            return False
        try:
            chunk = os.read(master, 4096)
            if not chunk:
                return False
            captured.extend(chunk)
            handle_queries()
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

    def test_choose_case_sensitive_distinguishes_colliding_keys_and_aliases_others(self) -> None:
        items = [
            TUI.MenuItem("d", "diff", "diff"),
            TUI.MenuItem("s", "skip", "skip"),
            TUI.MenuItem("S", "Skip-conflicts", "Skip-conflicts"),
        ]
        # Colliding keys remain strictly case-sensitive.
        self.assertEqual(
            TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["s"]), case_sensitive=True),
            "skip",
        )
        self.assertEqual(
            TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["S"]), case_sensitive=True),
            "Skip-conflicts",
        )
        # Non-colliding keys accept opposite case.
        self.assertEqual(
            TUI.choose(items, stream=io.StringIO(), key_reader=_keys(["D"]), case_sensitive=True),
            "diff",
        )
        # Exact duplicates still fail even in case-sensitive mode.
        with self.assertRaises(ValueError):
            TUI.choose(
                [TUI.MenuItem("S", "1", "One"), TUI.MenuItem("S", "2", "Two")],
                stream=io.StringIO(),
                key_reader=_keys(["esc"]),
                case_sensitive=True,
            )
        # Default mode stays case-insensitive.
        with self.assertRaises(ValueError):
            TUI.choose(
                [TUI.MenuItem("s", "1", "One"), TUI.MenuItem("S", "2", "Two")],
                stream=io.StringIO(),
                key_reader=_keys(["esc"]),
            )

    def test_chezmoi_prompt_parsing_menu_and_wire_bytes(self) -> None:
        q_changed = TUI._parse_chezmoi_question(
            b"\x1b[1m.config/mimeapps.list\x1b[0m has changed since chezmoi last wrote it; action?\r\n"
        )
        self.assertEqual(q_changed, TUI.ChezmoiQuestion("changed", ".config/mimeapps.list", ".config/mimeapps.list has changed since chezmoi last wrote it; action?"))
        self.assertEqual(
            TUI._parse_chezmoi_question(b"\rfoo.txt already exists; action?\r\n"),
            TUI.ChezmoiQuestion("exists", "foo.txt", "foo.txt already exists; action?"),
        )
        self.assertEqual(
            TUI._parse_chezmoi_question(b"Apply new.txt?\r\n"),
            TUI.ChezmoiQuestion("apply", "new.txt", "Apply new.txt?"),
        )
        self.assertEqual(
            TUI._parse_chezmoi_question(b"Remove old.txt?\r\n"),
            TUI.ChezmoiQuestion("remove", "old.txt", "Remove old.txt?"),
        )
        self.assertIsNone(TUI._parse_chezmoi_question(b"Plain status output\n"))

        expected_conflict = ["diff", "overwrite", "all-overwrite", "skip", "Skip-conflicts", "quit"]
        for raw in (
            b"\x1b[?25l\x1b[?2004h\r> \x1b[7md\x1b[0m\x1b[38;5;240miff/overwrite/all-overwrite/skip/Skip-conflicts/quit\x1b[0m\x1b[K\r",
            b"\x1b[?25l\x1b[?2004h\r> diff/overwrite/all-overwrite/skip/Skip-conflicts/quit\x1b[K\r",
            b"\x1b[?25l\x1b[?2004h\r> \x1b[7md\x1b[0m\x1b[90miff/overwrite/all-overwrite/skip/Skip-conflicts/quit\x1b[0m\x1b[K\r",
            b"\x1b[?25l\x1b[?2004h\r> \x1b[7md\x1b[0m\x1b[38;5;240miff/overwrite/all-overwrite/skip/Skip\x1b[0m\r",
        ):
            self.assertEqual(TUI._parse_chezmoi_bubbletea_choices(raw, "changed"), expected_conflict)

        self.assertEqual(
            TUI._parse_chezmoi_bubbletea_choices(
                b"\x1b[?25l\x1b[?2004h\r> \x1b[7md\x1b[0m\x1b[38;5;240miff/yes/no/all/quit\x1b[0m\x1b[K\r",
                "apply",
            ),
            ["diff", "yes", "no", "all", "quit"],
        )

        # Fallback for unseen future choice lists when erase-to-EOL marker is present.
        self.assertEqual(
            TUI._parse_chezmoi_bubbletea_choices(
                b"\x1b[?25l\x1b[?2004h\r> \x1b[7md\x1b[0miff/merge/quit\x1b[K\r",
                "changed",
            ),
            ["diff", "merge", "quit"],
        )
        self.assertIsNone(TUI._parse_chezmoi_bubbletea_choices(b"not a bubbletea frame\n", "changed"))

        assert q_changed is not None
        header, items, case_sensitive, hint = TUI._build_chezmoi_menu(q_changed, expected_conflict)
        self.assertTrue(header.startswith(".config/mimeapps.list"))
        self.assertTrue(case_sensitive)
        self.assertIn("Shift+S", hint)
        self.assertEqual([(i.key, i.value, i.tone) for i in items], [
            ("d", "diff", "default"),
            ("o", "overwrite", "warn"),
            ("a", "all-overwrite", "danger"),
            ("s", "skip", "default"),
            ("S", "Skip-conflicts", "default"),
            ("q", "quit", "muted"),
        ])

        for ch, expected_wire in (
            ("diff", b"d"),
            ("overwrite", b"o"),
            ("all-overwrite", b"a"),
            ("skip", b"s"),
            ("Skip-conflicts", b"S"),
            ("quit", b"q"),
        ):
            self.assertEqual(TUI._chezmoi_choice_wire_bytes(ch, expected_conflict), expected_wire)
        # Shared prefixes send minimal unique abbreviation; non-unique sends full choice + CR.
        self.assertEqual(TUI._chezmoi_choice_wire_bytes("foo", ["foo", "far", "quit"]), b"fo")
        self.assertEqual(TUI._chezmoi_choice_wire_bytes("skip", ["skip", "skip-all", "quit"]), b"skip\r")

    def _make_chezmoi_conflict_env(self, root: Path, files: dict[str, tuple[str, str, str]]) -> tuple[Path, Path, Path]:
        src = root / "src"
        dst = root / "dst"
        state = root / "state.boltdb"
        cfg = root / "chezmoi.toml"
        src.mkdir()
        dst.mkdir()
        cfg.write_text(f'sourceDir = "{src}"\ndestDir = "{dst}"\n', encoding="utf-8")
        for name, (v1, _local, _v2) in files.items():
            (src / name).write_text(v1, encoding="utf-8")
        subprocess.run(
            ["chezmoi", "--config", str(cfg), "--persistent-state", str(state), "apply", "--force"],
            check=True,
        )
        for name, (_v1, local, v2) in files.items():
            (dst / name).write_text(local, encoding="utf-8")
            (src / name).write_text(v2, encoding="utf-8")
        return dst, cfg, state

    def test_pty_chezmoi_apply_conflict_diff_overwrite_and_skip_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {
                    "a.txt": ("v1\n", "local-a\n", "v2-a\n"),
                    "b.txt": ("v1\n", "local-b\n", "v2-b\n"),
                },
            )
            rc, raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [
                    ("a.txt · changed since last apply", b"d"),
                    ("a.txt · changed since last apply", b"o"),
                    ("b.txt · changed since last apply", b"S"),
                ],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            self.assertNotIn("diff/overwrite/all-overwrite/skip/Skip-conflicts/quit", plain)
            self.assertIn("\033[1;4;33md\033[0m\033[1;37miff\033[0m", raw)
            self.assertIn("\033[1;4;33mS\033[0mkip-conflicts", raw)
            self.assertIn("\033[31m-local-a", raw)
            self.assertIn("+v2-a", plain)
            self.assertEqual((dst / "a.txt").read_text(encoding="utf-8"), "v2-a\n")
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "local-b\n")

    def test_pty_chezmoi_apply_skip_esc_all_overwrite_interactive_and_50_cols(self) -> None:
        # skip only a.txt, then Esc on b.txt leaves b.txt untouched.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {
                    "a.txt": ("v1\n", "local-a\n", "v2-a\n"),
                    "b.txt": ("v1\n", "local-b\n", "v2-b\n"),
                },
            )
            rc, _raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [
                    ("a.txt · changed since last apply", b"s"),
                    ("b.txt · changed since last apply", b"\x1b"),
                ],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            self.assertEqual((dst / "a.txt").read_text(encoding="utf-8"), "local-a\n")
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "local-b\n")

        # all-overwrite updates both files.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {
                    "a.txt": ("v1\n", "local-a\n", "v2-a\n"),
                    "b.txt": ("v1\n", "local-b\n", "v2-b\n"),
                },
            )
            rc, _raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [("a.txt · changed since last apply", b"a")],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            self.assertEqual((dst / "a.txt").read_text(encoding="utf-8"), "v2-a\n")
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "v2-b\n")

        # --interactive renders diff/yes/no/all/quit menu.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            dst = root / "dst"
            state = root / "state.boltdb"
            cfg = root / "chezmoi.toml"
            src.mkdir()
            dst.mkdir()
            cfg.write_text(f'sourceDir = "{src}"\ndestDir = "{dst}"\n', encoding="utf-8")
            (src / "new.txt").write_text("hello\n", encoding="utf-8")
            rc, _raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                    "--interactive",
                ],
                [("Apply new.txt", b"y")],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            self.assertEqual((dst / "new.txt").read_text(encoding="utf-8"), "hello\n")
            self.assertNotIn("diff/yes/no/all/quit", plain)

        # Narrow 50-col PTY still displays all 6 conflict options without line overflow.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {"a.txt": ("v1\n", "local-a\n", "v2-a\n")},
            )
            rc, raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [("Skip-conflicts", b"q")],
                rows=24,
                cols=50,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            for opt in ("diff", "overwrite", "all-overwrite", "skip", "Skip-conflicts", "quit"):
                self.assertIn(opt, plain)
            cleaned = re.sub(r"\x1b\]11;\?(?:\x1b\\|\x07)", "", raw)
            cleaned = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", cleaned).replace("\r", "")
            for line in cleaned.splitlines():
                self.assertLessEqual(
                    TUI.display_width(line),
                    50,
                    msg=f"PTY 50-col chezmoi-apply overflow: {line!r}",
                )

    def test_pty_chezmoi_apply_passthrough_no_newline_prompt_and_dotf_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_chezmoi"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "printf 'Password: '\n"
                "IFS= read -r pw\n"
                "printf 'GOT=%s\\n' \"$pw\"\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            rc, _raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [("Password: ", b"secret-token\r")],
                rows=24,
                cols=80,
                timeout=3.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("GOT=secret-token", plain)

        # executable_dotf apply wraps chezmoi in TTY and invokes chezmoi directly in non-TTY.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd, env, _just_log, chezmoi_log, _host_log = self._make_stub_dotf_env(root, host_rc=0)
            res = subprocess.run(
                [*cmd, "apply", "--dry-run"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
            self.assertEqual(chezmoi_log.read_text(encoding="utf-8").strip(), "apply --dry-run")

            # In TTY mode, dotf apply invokes the PTY proxy and renders our menu.
            repo = root / "repo"
            stub_cz = root / "bin" / "chezmoi"
            stub_cz.write_text(
                "#!/usr/bin/env bash\n"
                "printf 'foo.txt has changed since chezmoi last wrote it; action?\\r\\n'\n"
                "printf '\\033[?25l\\033[?2004h\\r> \\033[7md\\033[0m\\033[38;5;240miff/overwrite/all-overwrite/skip/Skip-conflicts/quit\\033[0m\\033[K\\r'\n"
                "IFS= read -r -n1 ch\n"
                "printf '\\033[2K\\r\\033[?2004l\\033[?25h'\n"
                f"printf '%s:%s\\n' \"$*\" \"$ch\" >> {str(chezmoi_log)!r}\n",
                encoding="utf-8",
            )
            os.chmod(stub_cz, 0o755)
            self.assertTrue((repo / "scripts" / "dotf_tui.py").exists())
            rc, _raw, plain = _run_pty(
                [*cmd, "apply", "--verbose"],
                [("foo.txt · changed since last apply", b"S")],
                env=env,
                rows=24,
                cols=100,
            )
            self.assertEqual(rc, 0, plain)
            lines = chezmoi_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[-1], "apply --verbose:S")

    def test_pty_chezmoi_apply_stale_ready_sigstop_race(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            started_file = root / "stub_started"
            ready_file = root / "prompt_written"
            choice_log = root / "choice.log"
            stub = root / "fake_chezmoi"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                f"printf '1\\n' > {str(started_file)!r}\n"
                "sleep 0.15\n"
                "printf 'foo.txt has changed since chezmoi last wrote it; action?\\r\\n'\n"
                "printf '\\033[?25l\\033[?2004h\\r> \\033[7md\\033[0m\\033[38;5;240miff/overwrite/all-overwrite/skip/Skip-conflicts/quit\\033[0m\\033[K\\r'\n"
                f"printf '1\\n' > {str(ready_file)!r}\n"
                "IFS= read -r -n1 ch\n"
                "printf '\\033[2K\\r\\033[?2004l\\033[?25h'\n"
                f"printf '%s\\n' \"$ch\" > {str(choice_log)!r}\n"
                "printf 'DONE_AFTER_CHOICE\\n'\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))

            def preexec() -> None:
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            env = dict(os.environ, TERM="xterm-256color")
            env.pop("NO_COLOR", None)
            proc = subprocess.Popen(
                [sys.executable, "-c", code],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                preexec_fn=preexec,
                env=env,
            )
            os.close(slave)
            captured = bytearray()
            try:
                import signal as _signal

                deadline = time.monotonic() + 3.0
                while not started_file.is_file() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(started_file.is_file(), "proxy did not start stub before SIGSTOP")
                os.kill(proc.pid, _signal.SIGSTOP)
                deadline = time.monotonic() + 3.0
                while not ready_file.is_file() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready_file.is_file(), "stub did not emit prompt while proxy was stopped")
                # Queue outer stdin so master_fd and stdin_fd are ready in the same select() tick.
                os.write(master, b"x")
                os.kill(proc.pid, _signal.SIGCONT)

                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    r, _, _ = select.select([master], [], [], 0.05)
                    if r:
                        captured.extend(os.read(master, 4096))
                    if "foo.txt · changed since last apply" in TUI.strip_ansi(captured.decode("utf-8", errors="replace")):
                        break
                self.assertIn(
                    "foo.txt · changed since last apply",
                    TUI.strip_ansi(captured.decode("utf-8", errors="replace")),
                )
                cursor = len(captured)
                os.write(master, b"s")
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    r, _, _ = select.select([master], [], [], 0.05)
                    if r:
                        try:
                            chunk = os.read(master, 4096)
                        except OSError:
                            break
                        if not chunk:
                            break
                        captured.extend(chunk)
                    if proc.poll() is not None:
                        break
                while select.select([master], [], [], 0.05)[0]:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    captured.extend(chunk)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
                self.assertEqual(proc.poll(), 0, TUI.strip_ansi(captured.decode("utf-8", errors="replace")))
                self.assertIn("DONE_AFTER_CHOICE", TUI.strip_ansi(captured[cursor:].decode("utf-8", errors="replace")))
                self.assertEqual(choice_log.read_text(encoding="utf-8").strip(), "s")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2)
                os.close(master)

    def test_pty_chezmoi_apply_typeahead_oo_ctrl_d_and_ctrl_c(self) -> None:
        # Burst "oo" on a.txt must not overwrite b.txt without displaying b.txt's menu.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {
                    "a.txt": ("v1\n", "local-a\n", "v2-a\n"),
                    "b.txt": ("v1\n", "local-b\n", "v2-b\n"),
                },
            )
            rc, _raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [
                    ("a.txt · changed since last apply", b"oo"),
                    ("b.txt · changed since last apply", b"q"),
                ],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
            )
            self.assertEqual(rc, 0, plain)
            self.assertEqual((dst / "a.txt").read_text(encoding="utf-8"), "v2-a\n")
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "local-b\n")

        # Key typed during PASSTHROUGH (before conflict prompt arrives) must not answer the prompt.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {"b.txt": ("v1\n", "local-b\n", "v2-b\n")},
            )
            hook = root / "src" / "run_before_01_wait.sh"
            hook.write_text(
                "#!/usr/bin/env bash\n"
                "echo BEFORE_WAIT\n"
                "sleep 0.4\n",
                encoding="utf-8",
            )
            os.chmod(hook, 0o755)
            rc, _raw, plain = _run_pty(
                [
                    sys.executable,
                    str(TOOL),
                    "chezmoi-apply",
                    "--",
                    "--config",
                    str(cfg),
                    "--persistent-state",
                    str(state),
                ],
                [
                    ("BEFORE_WAIT", b"o"),
                    ("b.txt · changed since last apply", b"q"),
                ],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
                timeout=6.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "local-b\n")

        # Ctrl+D and Ctrl+C both cancel cleanly without leaving chezmoi hung.
        for key in (b"\x04", b"\x03"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                dst, cfg, state = self._make_chezmoi_conflict_env(
                    root,
                    {"a.txt": ("v1\n", "local-a\n", "v2-a\n")},
                )
                rc, _raw, plain = _run_pty(
                    [
                        sys.executable,
                        str(TOOL),
                        "chezmoi-apply",
                        "--",
                        "--config",
                        str(cfg),
                        "--persistent-state",
                        str(state),
                    ],
                    [("a.txt · changed since last apply", key)],
                    rows=24,
                    cols=100,
                    reply_terminal_queries=True,
                    timeout=4.0,
                )
                self.assertEqual(rc, 0, plain)
                self.assertIn("cancelled", plain)
                self.assertEqual((dst / "a.txt").read_text(encoding="utf-8"), "local-a\n")

    def test_pty_chezmoi_apply_detached_descendant_signal_and_missing_executable(self) -> None:
        # Child exits rc=3 while a detached descendant holds the slave PTY open.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pidfile = root / "sleep.pid"
            stub = root / "fake_chezmoi"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                f"setsid sleep 15 & echo $! > {str(pidfile)!r}\n"
                "echo BEFORE_EXIT\n"
                "exit 3\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            started = time.monotonic()
            try:
                rc, _raw, plain = _run_pty([sys.executable, "-c", code], [], rows=24, cols=80, timeout=3.0)
                elapsed = time.monotonic() - started
                self.assertEqual(rc, 3, plain)
                self.assertLess(elapsed, 3.0, f"Proxy hung with detached descendant: {elapsed:.2f}s")
                self.assertIn("BEFORE_EXIT", plain)
            finally:
                if pidfile.is_file():
                    try:
                        import signal as _signal

                        os.kill(int(pidfile.read_text(encoding="utf-8").strip()), _signal.SIGKILL)
                    except (OSError, ValueError):
                        pass

        # Slow outer reader must not lose tail output after the child exits.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_chezmoi_tail"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "for i in $(seq 1 3000); do printf 'LINE_%04d\\n' \"$i\"; done\n"
                "printf 'FINAL_TAIL_MARKER\\n'\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

            def preexec() -> None:
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            env = dict(os.environ, TERM="xterm-256color")
            env.pop("NO_COLOR", None)
            proc = subprocess.Popen(
                [sys.executable, "-c", code],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                preexec_fn=preexec,
                env=env,
            )
            os.close(slave)
            captured = bytearray()
            try:
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    ready, _, _ = select.select([master], [], [], 0.1)
                    if ready:
                        try:
                            chunk = os.read(master, 4096)
                        except OSError:
                            break
                        if not chunk:
                            break
                        captured.extend(chunk)
                        time.sleep(0.01)
                    elif proc.poll() is not None:
                        break
                rc = proc.wait(timeout=2)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2)
                os.close(master)
            plain = TUI.strip_ansi(captured.decode("utf-8", errors="replace"))
            self.assertEqual(rc, 0, plain[-400:])
            self.assertIn("LINE_3000", plain)
            self.assertIn("FINAL_TAIL_MARKER", plain)

        # Child killed by SIGTERM returns 128 + SIGTERM (143).
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_chezmoi_term"
            stub.write_text("#!/usr/bin/env bash\nkill -TERM $$\n", encoding="utf-8")
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            rc, _raw, plain = _run_pty([sys.executable, "-c", code], [], rows=24, cols=80, timeout=3.0)
            self.assertEqual(rc, 143, plain)

        # Missing executable returns 127 without a Python traceback in both non-TTY and TTY modes.
        missing = "/nonexistent/dotf-chezmoi-missing"
        res = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={missing!r}))",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(res.returncode, 127)
        self.assertNotIn(b"Traceback", res.stderr)
        self.assertIn(missing.encode(), res.stderr)

        rc, _raw, plain = _run_pty(
            [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={missing!r}))",
            ],
            [],
            rows=24,
            cols=80,
            timeout=3.0,
        )
        self.assertEqual(rc, 127, plain)
        self.assertNotIn("Traceback", plain)
        self.assertIn(missing, plain)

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

    def test_canonical_input_buffer_editing_signals_replies_and_echo_strip(self) -> None:
        def _drain_fd(fd: int, wait: float = 0.05) -> bytes:
            out = bytearray()
            while select.select([fd], [], [], wait)[0]:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out.extend(chunk)
            return bytes(out)

        # UTF-8 VERASE, VKILL, VWERASE, VEOF, and terminal query reply passthrough.
        master, slave = pty.openpty()
        out_r, out_w = os.pipe()
        try:
            buf = TUI._CanonicalInputBuffer()
            buf.feed(master, out_w, "café".encode("utf-8"))
            self.assertEqual(_drain_fd(out_r), "café".encode("utf-8"))
            self.assertEqual(_drain_fd(slave), b"")
            buf.feed(master, out_w, b"\x7f")
            self.assertEqual(_drain_fd(out_r), b"\b \b")
            buf.feed(master, out_w, b"\r")
            self.assertEqual(_drain_fd(slave), b"caf\n")
            self.assertEqual(bytes(buf.pending_echo_suppress), b"caf")
            buf.pending_echo_suppress.clear()
            _drain_fd(master)

            buf.feed(master, out_w, b"hello")
            self.assertEqual(_drain_fd(out_r), b"hello")
            buf.feed(master, out_w, b"\x15")
            self.assertEqual(_drain_fd(out_r), b"\b \b" * 5)
            buf.feed(master, out_w, b"ok\r")
            self.assertEqual(_drain_fd(slave), b"ok\n")
            buf.pending_echo_suppress.clear()
            _drain_fd(master)

            buf.feed(master, out_w, b"foo bar  ")
            self.assertEqual(_drain_fd(out_r), b"foo bar  ")
            buf.feed(master, out_w, b"\x17")
            self.assertEqual(_drain_fd(out_r), b"\b \b" * 5)
            buf.feed(master, out_w, b"\r")
            self.assertEqual(_drain_fd(slave), b"foo \n")
            buf.pending_echo_suppress.clear()
            _drain_fd(master)

            buf.feed(master, out_w, b"ab")
            self.assertEqual(_drain_fd(out_r), b"ab")
            buf.feed(master, out_w, b"\x04")
            self.assertEqual(_drain_fd(slave), b"ab")
            self.assertEqual(bytes(buf.pending_echo_suppress), b"ab")
            buf.pending_echo_suppress.clear()
            _drain_fd(master)

            # Terminal query replies mixed with canonical text bypass staging and reach master
            # immediately without waiting for newline.
            buf2 = TUI._CanonicalInputBuffer()
            buf2.feed(master, out_w, b"a\x1b]11;rgb:1111/1111/1111\x1b\\b\x1b[1;1Rc")
            self.assertEqual(_drain_fd(out_r), b"abc")
            # Switch slave to non-canonical mode solely so _drain_fd(slave) returns queued replies
            # without needing a trailing LF.
            attrs = termios.tcgetattr(slave)
            attrs[3] &= ~(termios.ICANON | termios.ISIG)
            termios.tcsetattr(slave, termios.TCSANOW, attrs)
            self.assertEqual(_drain_fd(slave), b"\x1b]11;rgb:1111/1111/1111\x1b\\\x1b[1;1R")
            attrs[3] |= termios.ICANON
            termios.tcsetattr(slave, termios.TCSANOW, attrs)

            # With ISIG enabled and NOFLSH disabled, VINTR and VSUSP flush both staged entries
            # and pending_echo_suppress while forwarding the signal byte immediately.
            base_attrs = termios.tcgetattr(master)
            base_attrs[3] |= termios.ISIG
            base_attrs[3] &= ~termios.NOFLSH
            for sig_byte in (b"\x03", b"\x1a"):
                buf2.entries = [(ord("a"), b"a"), (ord("b"), b"b")]
                buf2.pending_echo_suppress = bytearray(b"stale")
                with mock.patch("dotf_tui_under_test.termios.tcgetattr", return_value=base_attrs), mock.patch(
                    "dotf_tui_under_test._write_all"
                ) as mock_write:
                    buf2.feed(master, out_w, sig_byte)
                    self.assertEqual(buf2.entries, [])
                    self.assertEqual(bytes(buf2.pending_echo_suppress), b"")
                    mock_write.assert_called_with(master, sig_byte)

            # Disabling ECHO flushes previously echoed staged entries, then keeps hidden entries.
            no_echo_attrs = termios.tcgetattr(master)
            no_echo_attrs[3] |= termios.ICANON
            no_echo_attrs[3] &= ~termios.ECHO
            buf2.entries = [(ord("x"), b"x")]
            buf2.echo_at_cursor = True
            with mock.patch("dotf_tui_under_test.termios.tcgetattr", return_value=no_echo_attrs), mock.patch(
                "dotf_tui_under_test._write_all"
            ) as mock_write:
                buf2.feed(master, out_w, b"p")
                self.assertEqual(buf2.entries, [(ord("p"), b"")])
                mock_write.assert_called_once_with(out_w, b"\b \b")
                mock_write.reset_mock()
                buf2.feed(master, out_w, b"w\n")
                mock_write.assert_called_once_with(master, b"pw\n")

            # Re-enabling ECHO flushes partial hidden entries so abandoned secrets cannot leak.
            echo_on_attrs = termios.tcgetattr(master)
            echo_on_attrs[3] |= termios.ICANON | termios.ECHO
            buf2.entries = [(ord("s"), b""), (ord("e"), b""), (ord("c"), b"")]
            buf2.echo_at_cursor = False
            with mock.patch("dotf_tui_under_test.termios.tcgetattr", return_value=echo_on_attrs), mock.patch(
                "dotf_tui_under_test._write_all"
            ) as mock_write:
                buf2.feed(master, out_w, b"y\n")
                self.assertEqual(buf2.entries, [])
                mock_write.assert_called_once_with(master, b"y\n")

            # With ICRNL disabled, CR does not commit the canonical line.
            no_icrnl_attrs = termios.tcgetattr(master)
            no_icrnl_attrs[0] &= ~termios.ICRNL
            no_icrnl_attrs[3] |= termios.ICANON
            buf2.entries.clear()
            with mock.patch("dotf_tui_under_test.termios.tcgetattr", return_value=no_icrnl_attrs), mock.patch(
                "dotf_tui_under_test._write_all"
            ) as mock_write:
                buf2.feed(master, out_w, b"a\r")
                self.assertEqual([e[0] for e in buf2.entries], [ord("a"), 0x0D])
                self.assertNotIn(mock.call(master, b"a\r"), mock_write.call_args_list)
        finally:
            os.close(out_r)
            os.close(out_w)
            os.close(master)
            os.close(slave)

        # strip_pending_echo handles split chunks, mismatches, and interleaved child output.
        stripper = TUI._CanonicalInputBuffer()
        stripper.pending_echo_suppress.extend(b"hello")
        self.assertEqual(stripper.strip_pending_echo(b"he"), b"")
        self.assertEqual(stripper.strip_pending_echo(b"lloworld"), b"world")
        self.assertEqual(bytes(stripper.pending_echo_suppress), b"")

        stripper.pending_echo_suppress.extend(b"hello")
        self.assertEqual(stripper.strip_pending_echo(b"hx"), b"x")
        self.assertEqual(bytes(stripper.pending_echo_suppress), b"")

        stripper.pending_echo_suppress.extend(b"hello")
        self.assertEqual(stripper.strip_pending_echo(b"OK"), b"OK")
        self.assertEqual(bytes(stripper.pending_echo_suppress), b"")

        stripper.pending_echo_suppress.extend(b"hello")
        self.assertEqual(stripper.strip_pending_echo(b"PROMPT> hello"), b"PROMPT> hello")
        self.assertEqual(bytes(stripper.pending_echo_suppress), b"")

    def test_pty_chezmoi_apply_preempted_flush_still_blocks_typeahead(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst, cfg, state = self._make_chezmoi_conflict_env(
                root,
                {"b.txt": ("v1\n", "local-b\n", "v2-b\n")},
            )
            hook = root / "src" / "run_before_01_wait.sh"
            hook.write_text(
                "#!/usr/bin/env bash\n"
                "echo BEFORE_WAIT\n"
                "sleep 0.4\n",
                encoding="utf-8",
            )
            os.chmod(hook, 0o755)
            code = (
                f"import sys, time; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                "import dotf_tui as t; "
                "orig = t._flush_pty_slave_input; "
                "t._flush_pty_slave_input = lambda fd: (time.sleep(0.05), orig(fd))[1]; "
                f"raise SystemExit(t.run_chezmoi_apply(['--config', {str(cfg)!r}, '--persistent-state', {str(state)!r}]))"
            )
            rc, _raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [
                    ("BEFORE_WAIT", b"o"),
                    ("b.txt · changed since last apply", b"q"),
                ],
                rows=24,
                cols=100,
                reply_terminal_queries=True,
                timeout=6.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("b.txt · changed since last apply", plain)
            self.assertEqual((dst / "b.txt").read_text(encoding="utf-8"), "local-b\n")

    def test_pty_chezmoi_apply_canonical_prompts_ctrl_c_and_raw_mode(self) -> None:
        # Char-by-char canonical prompt with Backspace and no double echo.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_prompt"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "printf 'Password: '\n"
                "IFS= read -r pw\n"
                "printf 'GOT=%s\\n' \"$pw\"\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            rc, raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [
                    ("Password: ", b"s"),
                    ("s", b"e"),
                    ("e", b"x"),
                    ("x", b"\x7f"),
                    ("\b \b", b"c"),
                    ("c", b"\r"),
                ],
                rows=24,
                cols=80,
                timeout=3.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("GOT=sec", plain)
            self.assertEqual(raw.count("sec"), 1, repr(raw))

            rc, _raw2, plain2 = _run_pty(
                [sys.executable, "-c", code],
                [
                    ("Password: ", b"a"),
                    ("a", b"b"),
                    ("b", b"c"),
                    ("c", b"\r"),
                ],
                rows=24,
                cols=80,
                timeout=3.0,
            )
            self.assertEqual(rc, 0, plain2)
            self.assertIn("GOT=abc", plain2)
            self.assertEqual(plain2.split("GOT=", 1)[0].count("abc"), 1, repr(plain2))
            self.assertNotIn("abcabc", plain2, repr(plain2))

        # Hidden-echo (stty -echo) canonical prompt reads char-by-char without echoing input.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_secret"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "stty -echo\n"
                "printf 'Secret: '\n"
                "IFS= read -r pw\n"
                "stty echo\n"
                "printf '\\nGOT=%s\\n' \"$pw\"\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

            def preexec() -> None:
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            env = dict(os.environ, TERM="xterm-256color")
            env.pop("NO_COLOR", None)
            proc = subprocess.Popen(
                [sys.executable, "-c", code],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                preexec_fn=preexec,
                env=env,
            )
            os.close(slave)
            captured = bytearray()
            try:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    if select.select([master], [], [], 0.05)[0]:
                        captured.extend(os.read(master, 4096))
                    if b"Secret: " in captured:
                        break
                self.assertIn(b"Secret: ", captured)
                for ch in (b"p", b"w", b"x", b"\x7f", b"1", b"\r"):
                    os.write(master, ch)
                    time.sleep(0.02)
                deadline = time.monotonic() + 3.0
                while proc.poll() is None and time.monotonic() < deadline:
                    if select.select([master], [], [], 0.05)[0]:
                        try:
                            captured.extend(os.read(master, 4096))
                        except OSError:
                            break
                while select.select([master], [], [], 0.05)[0]:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    captured.extend(chunk)
                self.assertEqual(proc.poll(), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2)
                os.close(master)
            plain = TUI.strip_ansi(captured.decode("utf-8", errors="replace"))
            self.assertIn("GOT=pw1", plain)
            before_got = plain.split("Secret: ", 1)[1].split("GOT=", 1)[0]
            for leaked in ("p", "w", "x", "1"):
                self.assertNotIn(leaked, before_got, repr(plain))

        # Immediate Ctrl+C (\x03) interrupts canonical sleeping child without requiring Enter.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_sleep"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo SLEEPING\n"
                "exec sleep 10\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            started = time.monotonic()
            rc, _raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [("SLEEPING", b"\x03")],
                rows=24,
                cols=80,
                timeout=3.0,
            )
            elapsed = time.monotonic() - started
            self.assertEqual(rc, 130, plain)
            self.assertLess(elapsed, 3.0, f"Ctrl+C did not interrupt sleep promptly: {elapsed:.2f}s")

        # Raw mode (stty -icanon -echo) discards stale canonical type-ahead and forwards raw key immediately.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_raw"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo BEFORE_RAW\n"
                "sleep 0.25\n"
                "stty -icanon -echo\n"
                "echo RAW_READY\n"
                "ch=$(dd bs=1 count=1 2>/dev/null)\n"
                "stty icanon echo\n"
                "printf 'CH=%s\\n' \"$ch\"\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            rc, _raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [
                    ("BEFORE_RAW", b"x"),
                    ("RAW_READY", b"z"),
                ],
                rows=24,
                cols=80,
                timeout=4.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("CH=z", plain)
            self.assertNotIn("CH=x", plain)

        # Type-ahead captured while ECHO is on must be discarded when getpass disables ECHO.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "fake_getpass"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                "echo WAITING\n"
                "sleep 0.3\n"
                f"exec {sys.executable} -c 'import getpass; print(\"GOT=\" + getpass.getpass(\"Pass: \"), flush=True)'\n",
                encoding="utf-8",
            )
            os.chmod(stub, 0o755)
            code = (
                f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                f"import dotf_tui as t; raise SystemExit(t.run_chezmoi_apply((), executable={str(stub)!r}))"
            )
            rc, _raw, plain = _run_pty(
                [sys.executable, "-c", code],
                [
                    ("WAITING", b"x"),
                    ("Pass: ", b"pw\r"),
                ],
                rows=24,
                cols=80,
                timeout=4.0,
            )
            self.assertEqual(rc, 0, plain)
            self.assertIn("GOT=pw", plain)
            self.assertNotIn("GOT=xpw", plain)
            before_got = plain.split("Pass: ", 1)[1].split("GOT=", 1)[0]
            for leaked in ("p", "w"):
                self.assertNotIn(leaked, before_got, repr(plain))

    def test_pause_enters_raw_terminal_before_printing_prompt(self) -> None:
        # 1. Strict call-order contract: enter raw mode (TCSAFLUSH) before writing the prompt.
        from contextlib import contextmanager

        events: list[str] = []

        class _FakeStream:
            def isatty(self) -> bool:
                return True

            def write(self, _text: str) -> int:
                events.append("write")
                return len(_text)

            def flush(self) -> None:
                events.append("flush")

        @contextmanager
        def _fake_raw(_fd: int, _out: object):
            events.append("enter_raw")
            try:
                yield
            finally:
                events.append("exit_raw")

        with mock.patch("dotf_tui_under_test.raw_terminal", _fake_raw), mock.patch(
            "dotf_tui_under_test.read_key", side_effect=lambda _fd: events.append("read_key") or " "
        ), mock.patch.object(TUI.sys.stdin, "isatty", return_value=True), mock.patch.object(
            TUI.sys.stdin, "fileno", return_value=0
        ):
            TUI.pause(stream=_FakeStream())  # type: ignore[arg-type]

        self.assertEqual(
            events,
            ["enter_raw", "write", "flush", "read_key", "exit_raw", "write", "flush"],
        )

        # 2. Deterministic PTY race regression: delaying raw_terminal must not discard a fast space.
        race_code = (
            f"import sys, time\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            "import dotf_tui as t\n"
            "orig = t.raw_terminal\n"
            "def slow_raw(*args, **kwargs):\n"
            "    time.sleep(0.05)\n"
            "    return orig(*args, **kwargs)\n"
            "t.raw_terminal = slow_raw\n"
            "t.pause()\n"
            "print('DONE_AFTER_PAUSE', flush=True)\n"
        )
        rc, _raw, plain = _run_pty(
            [sys.executable, "-c", race_code],
            [("Press any key", b" ")],
            rows=24,
            cols=80,
            timeout=3.0,
        )
        self.assertEqual(rc, 0, plain)
        self.assertIn("DONE_AFTER_PAUSE", plain)
        self.assertNotIn("... ", plain, repr(plain))

        # 3. Pre-prompt type-ahead is still flushed by TCSAFLUSH and does not dismiss pause early.
        flush_code = (
            f"import sys, time\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            "import dotf_tui as t\n"
            "print('BEFORE_PAUSE', flush=True)\n"
            "time.sleep(0.15)\n"
            "t.pause()\n"
            "print('AFTER_PAUSE', flush=True)\n"
        )
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

        def preexec() -> None:
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        env = dict(os.environ, TERM="xterm-256color")
        env.pop("NO_COLOR", None)
        proc = subprocess.Popen(
            [sys.executable, "-c", flush_code],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            preexec_fn=preexec,
            env=env,
        )
        os.close(slave)
        captured = bytearray()
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.05)[0]:
                    captured.extend(os.read(master, 4096))
                if b"BEFORE_PAUSE" in captured:
                    break
            self.assertIn(b"BEFORE_PAUSE", captured)
            os.write(master, b"x")
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.05)[0]:
                    captured.extend(os.read(master, 4096))
                if b"Press any key" in captured:
                    break
            self.assertIn(b"Press any key", captured)
            # Confirm queued 'x' was flushed and did not dismiss pause().
            time.sleep(0.15)
            while select.select([master], [], [], 0.01)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                captured.extend(chunk)
            self.assertIsNone(proc.poll(), TUI.strip_ansi(captured.decode("utf-8", errors="replace")))
            self.assertNotIn(b"AFTER_PAUSE", captured)
            os.write(master, b" ")
            deadline = time.monotonic() + 3.0
            while proc.poll() is None and time.monotonic() < deadline:
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        captured.extend(os.read(master, 4096))
                    except OSError:
                        break
            while select.select([master], [], [], 0.05)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                captured.extend(chunk)
            self.assertEqual(proc.poll(), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            os.close(master)
        plain = TUI.strip_ansi(captured.decode("utf-8", errors="replace"))
        self.assertIn("Press any key", plain)
        self.assertIn("AFTER_PAUSE", plain)


if __name__ == "__main__":
    unittest.main()
