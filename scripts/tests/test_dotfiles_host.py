#!/usr/bin/env python3
"""Hermetic regression tests for profileless composition."""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import os
import subprocess
import hashlib
import importlib.util
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "dotfiles_host.py"
SPEC = importlib.util.spec_from_file_location("dotfiles_host_under_test", TOOL)
assert SPEC and SPEC.loader
HOST_MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HOST_MODULE)


class DotfilesHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original_path = os.environ.get("PATH", "")
        cls._fake_bin = tempfile.TemporaryDirectory()
        systemctl = Path(cls._fake_bin.name) / "systemctl"
        systemctl.write_text(
            """#!/usr/bin/env bash
set -euo pipefail
if [[ -n ${DOTFILES_TEST_SYSTEMCTL_LOG:-} ]]; then
    printf '%s\\n' "$*" >>"$DOTFILES_TEST_SYSTEMCTL_LOG"
fi
if [[ "$*" == '--user daemon-reload' && ${DOTFILES_TEST_SYSTEMCTL_FAIL_RELOAD:-0} == 1 ]]; then
    exit 1
fi
""",
            encoding="utf-8",
        )
        systemctl.chmod(0o755)
        os.environ["PATH"] = f"{cls._fake_bin.name}:{cls._original_path}"

    @classmethod
    def tearDownClass(cls) -> None:
        os.environ["PATH"] = cls._original_path
        cls._fake_bin.cleanup()

    def run_tool(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        runtime = os.environ.copy()
        runtime["PYTHONDONTWRITEBYTECODE"] = "1"
        if env:
            runtime.update(env)
        return subprocess.run(["python3", str(TOOL), "--repo", str(ROOT), *args], text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, env=runtime)

    def test_current_host_fixture_resolves_all_bundles_and_nvidia(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text(
                'schema = 1\nbundles = ["gaming-core", "gaming-launchers", "gaming-tools", "backup", "local-ai", "productivity-extra"]\n\n[backup]\nrepository = "/tmp/restic-test"\n',
                encoding="utf-8",
            )
            caps = root / "caps.json"
            caps.write_text(json.dumps({"schema": 1, "gpu_vendors": ["nvidia"]}), encoding="utf-8")
            plan = json.loads(self.run_tool("resolve", "--host-config", str(host), "--capabilities", str(caps)).stdout)
        self.assertEqual(plan["bundles"], ["gaming-core", "gaming-launchers", "gaming-tools", "backup", "local-ai", "productivity-extra"])
        self.assertIn("gpu-nvidia", plan["capabilities"])
        self.assertIn("productivity-extra", plan["modules"])
        self.assertEqual(set(plan["package_scopes"]), {"base", "bundle:gaming-core", "bundle:gaming-launchers", "bundle:gaming-tools", "bundle:backup", "bundle:local-ai", "bundle:productivity-extra"})
        self.assertEqual(plan["compatibility"]["packages"]["noctalia"]["minimum"], "5.0.0_beta.9")
        self.assertEqual(plan["compatibility"]["packages"]["noctalia"]["stable_minimum"], "5.0.0")
        self.assertEqual(plan["compatibility"]["packages"]["hyprland"]["minimum"], "0.56.2")
        self.assertEqual(plan["compatibility"]["packages"]["kanata-bin"]["minimum"], "1.12.0")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["noctalia/notes"]["policy"], "minimum")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["noctalia/notes"]["minimum"], "1.0.3")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["0rgl/localsend-plus"]["policy"], "review")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["0rgl/localsend-plus"]["source"], "community")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["0rgl/localsend-plus"]["minimum"], "1.5.0")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["0rgl/localsend-plus"]["reviewed"], "1.5.1")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["jamesfeeder/special-workspaces"]["policy"], "review")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["jamesfeeder/special-workspaces"]["reviewed"], "1.7.0")
        self.assertEqual(plan["compatibility"]["noctalia_plugins"]["noctalia/timer"]["policy"], "local")
        self.assertTrue(plan["compatibility"]["noctalia_plugins"]["noctalia/ai-hub"]["optional_deploy"])

    def test_retired_rgb_host_preferences_are_ignored_during_migration(self) -> None:
        host = {
            "schema": 1,
            "bundles": ["backup", "rgb-openrgb"],
            "backup": {"repository": "/tmp/restic-test"},
            "rgb": {"enabled": True},
        }
        plan = HOST_MODULE.resolve(ROOT, host, {"schema": 1, "gpu_vendors": []}, True)
        self.assertEqual(plan["bundles"], ["backup"])
        self.assertNotIn("rgb-openrgb", plan["modules"])
        self.assertNotIn("bundle:rgb-openrgb", plan["package_scopes"])

    def test_compatibility_rejects_malformed_or_unknown_stable_transition(self) -> None:
        valid = {
            "packages": {
                "noctalia": {
                    "minimum": "5.0.0_beta.9",
                    "stable_minimum": "5.0.0",
                    "source": "native",
                }
            }
        }
        self.assertEqual(
            HOST_MODULE.compatibility_requirements({"compatibility": valid}),
            {"noctalia": {"minimum": "5.0.0_beta.9", "stable_minimum": "5.0.0", "source": "native"}},
        )
        invalid = {"packages": {"noctalia": {"minimum": "5.0.0_beta.9", "stable_minimum": "bad version/", "source": "native"}}}
        with self.assertRaisesRegex(ValueError, "Invalid stable_minimum"):
            HOST_MODULE.compatibility_requirements({"compatibility": invalid})
        unknown = {"packages": {"noctalia": {"minimum": "5.0.0_beta.9", "stable_minimum": "5.0.0", "future": "x", "source": "native"}}}
        with self.assertRaisesRegex(ValueError, "Unknown keys"):
            HOST_MODULE.compatibility_requirements({"compatibility": unknown})

    def test_noctalia_plugin_requirements_validation(self) -> None:
        valid = {
            "noctalia_plugins": {
                "jamesfeeder/special-workspaces": {
                    "label": "Noctalia Special Workspaces",
                    "source": "community",
                    "policy": "review",
                    "minimum": "1.4.0",
                    "reviewed": "1.7.0",
                    "repo_subdir": "special-workspaces",
                },
                "noctalia/notes": {
                    "label": "Noctalia Notes",
                    "source": "official",
                    "policy": "minimum",
                    "minimum": "1.0.3",
                },
                "noctalia/timer": {
                    "label": "Noctalia Timer",
                    "source": "local",
                    "policy": "local",
                    "version": "1.2.1",
                    "local_dir": "timer",
                    "optional_deploy": False,
                },
            }
        }
        parsed = HOST_MODULE.noctalia_plugin_requirements({"compatibility": valid})
        self.assertEqual(set(parsed), {"jamesfeeder/special-workspaces", "noctalia/notes", "noctalia/timer"})

        with self.assertRaisesRegex(ValueError, "Unknown keys"):
            HOST_MODULE.noctalia_plugin_requirements(
                {"compatibility": {"noctalia_plugins": {"a/b": {"label": "X", "source": "official", "policy": "minimum", "minimum": "1.0.0", "extra": 1}}}}
            )
        with self.assertRaisesRegex(ValueError, "Invalid policy"):
            HOST_MODULE.noctalia_plugin_requirements(
                {"compatibility": {"noctalia_plugins": {"a/b": {"label": "X", "source": "official", "policy": "pin", "minimum": "1.0.0"}}}}
            )
        with self.assertRaisesRegex(ValueError, "Invalid local_dir"):
            HOST_MODULE.noctalia_plugin_requirements(
                {"compatibility": {"noctalia_plugins": {"a/b": {"label": "X", "source": "local", "policy": "local", "version": "1.0.0"}}}}
            )
        with self.assertRaisesRegex(ValueError, "Invalid reviewed version"):
            HOST_MODULE.noctalia_plugin_requirements(
                {"compatibility": {"noctalia_plugins": {"a/b": {"label": "X", "source": "community", "policy": "review", "minimum": "1.0.0"}}}}
            )
        with self.assertRaisesRegex(ValueError, "Invalid repo_subdir"):
            HOST_MODULE.noctalia_plugin_requirements(
                {"compatibility": {"noctalia_plugins": {"a/b": {"label": "X", "source": "official", "policy": "minimum", "minimum": "1.0.0", "repo_subdir": "../bad"}}}}
            )

    def test_migrated_package_scopes_preserve_desktop_and_laptop_counts(self) -> None:
        with (ROOT / "packages.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        by_scope: dict[str, set[str]] = {}
        for scope, _category, package, _source in rows:
            by_scope.setdefault(scope, set()).add(package)
        self.assertEqual(len(by_scope["base"]), 142)
        self.assertEqual(len({package for packages in by_scope.values() for package in packages}), 160)
        self.assertIn("clang", by_scope["base"])
        for pkg in (
            "whisper-cpp",
            "ggml",
            "ggml-vulkan",
            "pipewire-audio",
            "pipewire-pulse",
            "libpulse",
            "wireplumber",
            "iproute2",
            "xdg-utils",
        ):
            self.assertIn(pkg, by_scope["base"])
        self.assertIn("chezmoi", by_scope["base"])
        self.assertIn("gum", by_scope["base"])
        self.assertIn("bat", by_scope["base"])
        self.assertIn("google-chrome", by_scope["base"])
        self.assertIn("antigravity-cli", by_scope["base"])
        self.assertIn("t3code-bin", by_scope["base"])
        self.assertIn("grok-bot-bin", by_scope["base"])
        self.assertIn("npm", by_scope["base"])
        self.assertIn("android-tools", by_scope["base"])
        self.assertIn("android-udev", by_scope["base"])
        self.assertIn("scrcpy", by_scope["base"])
        self.assertIn("deskflow", by_scope["base"])
        self.assertEqual(len(by_scope["bundle:gaming-core"]), 6)
        self.assertEqual(len(by_scope["bundle:gaming-launchers"]), 4)
        self.assertEqual(len(by_scope["bundle:gaming-tools"]), 2)
        self.assertEqual(len(by_scope["bundle:backup"]), 2)
        self.assertEqual(len(by_scope["bundle:local-ai"]), 1)
        self.assertIn("wtype", by_scope["bundle:local-ai"])
        self.assertEqual(len(by_scope["bundle:productivity-extra"]), 3)

    def test_old_laptop_and_future_amd_are_base_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text("schema = 1\nbundles = []\n", encoding="utf-8")
            for vendor in ("intel", "amd"):
                caps = root / f"{vendor}.json"
                caps.write_text(json.dumps({"schema": 1, "gpu_vendors": [vendor]}), encoding="utf-8")
                plan = json.loads(self.run_tool("resolve", "--host-config", str(host), "--capabilities", str(caps)).stdout)
                self.assertNotIn("gpu-nvidia", plan["capabilities"])
                self.assertEqual(plan["package_scopes"], ["base"])

    def test_generated_files_are_xdg_private_and_lua_is_executable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, state = root / "other-user" / "config", root / "other-user" / "state"
            host = root / "host.toml"
            host.write_text('''schema = 1
bundles = []
[hardware]
[[hardware.displays]]
name = "HDMI-A-1"
mode = "1920x1080@74.97"
position = "0x0"
scale = 1
vrr = false
[input]
keyboard_layouts = ["us", "es"]
toggle_layouts = true
local_dictation = true
[[input.devices]]
name = "Logitech M720"
accel_profile = "flat"
[workspaces]
left = "HDMI-A-1"
right = "HDMI-A-2"
split_after = 4
[audio]
cycle = true
ensure_on_start = true
auto_route = true
preferred_sink_prefix = "bluez_output.20_06_10_13_61_73."
''', encoding="utf-8")
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": [], "has_internal_panel": true, "backlights": ["intel_backlight"]}', encoding="utf-8")
            self.run_tool("resolve", "--host-config", str(host), "--capabilities", str(caps), "--write", env={"XDG_CONFIG_HOME": str(config), "XDG_STATE_HOME": str(state), "HOME": str(root / "other-home")})
            generated = state / "dotfiles" / "generated" / "hypr" / "config"
            monitors = (generated / "monitors.lua").read_text(encoding="utf-8")
            binds = (generated / "hardware-binds.lua").read_text(encoding="utf-8")
            self.assertIn("hl.monitor({ output", monitors)
            self.assertIn("audio-route-manager.service", monitors)
            self.assertNotIn("ensure-configured-audio", monitors)
            self.assertNotIn("CONTROL + ALT + SUPER + SHIFT + H", binds)
            self.assertIn(
                'hl.dsp.exec_cmd("cycle-desktop-audio-output")',
                (ROOT / "home/dot_config/hypr/config/user-binds.lua").read_text(encoding="utf-8"),
            )
            self.assertEqual((generated / "inputs.lua").stat().st_mode & 0o777, 0o600)

    def test_current_fixture_stages_audio_and_backup_without_overwriting_xdg(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, state = root / "config", root / "state"
            caps = root / "caps.json"
            caps.write_text(json.dumps({"schema": 1, "gpu_vendors": ["nvidia"]}), encoding="utf-8")
            self.run_tool("resolve", "--host-config", str(ROOT / "scripts/tests/fixtures/current-host.toml"), "--capabilities", str(caps), "--write", env={"XDG_CONFIG_HOME": str(config), "XDG_STATE_HOME": str(state)})
            audio = (state / "dotfiles/generated/audio.conf").read_text(encoding="utf-8")
            repository = (state / "dotfiles/staged/restic/repository").read_text(encoding="utf-8")
            self.assertIn("DOTFILES_AUDIO_BASE_PROFILE=output:hdmi-stereo", audio)
            self.assertIn("DOTFILES_AUDIO_PREFERRED_SINK_PREFIX=bluez_output.20_06_10_13_61_73.", audio)
            self.assertEqual(repository, "/mnt/backups/restic-desktop\n")
            monitors = (state / "dotfiles/generated/hypr/config/monitors.lua").read_text(encoding="utf-8")
            inputs = (state / "dotfiles/generated/hypr/config/inputs.lua").read_text(encoding="utf-8")
            user_inputs = (state / "dotfiles/generated/hypr/config/user-inputs.lua").read_text(encoding="utf-8")
            self.assertIn('output = "HDMI-A-1", mode = "1920x1080@74.97", position = "0x0", scale = "1"', monitors)
            self.assertIn('output = "HDMI-A-2", mode = "1920x1080@74.97", position = "1920x0", scale = "1"', monitors)
            self.assertIn('name = "logitech-m720-triathlon-multi-device-mouse-1", accel_profile = "flat"', inputs)
            self.assertIn('kb_layout = "us,es"', user_inputs)
            self.assertIn('HYPR_BIND("SUPER + Space"', user_inputs)
            self.assertIn('HYPR_BIND("CONTROL + ALT + SUPER + SHIFT + R"', user_inputs)
            self.assertIn("MUSIC_WORKSPACE = 3", user_inputs)
            self.assertIn("SCROLLING_WORKSPACE = 6", user_inputs)
            self.assertIn('[1] = ""', user_inputs)

    def test_auto_route_requires_a_preferred_sink_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text("schema = 1\nbundles = []\n[audio]\nauto_route = true\n", encoding="utf-8")
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_tool("resolve", "--host-config", str(host), "--capabilities", str(caps))

    def test_detection_isolates_clients_that_write_xdg_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            pactl = fake_bin / "pactl"
            pactl.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "mkdir -p \"$HOME/.config/pulse\"\n"
                "printf 'cookie\\n' >\"$HOME/.config/pulse/cookie\"\n"
                "printf '[]\\n'\n",
                encoding="utf-8",
            )
            pactl.chmod(0o755)
            caller_home = root / "caller-home"
            caller_config = caller_home / ".config"
            result = self.run_tool(
                "detect",
                env={
                    "HOME": str(caller_home),
                    "XDG_CONFIG_HOME": str(caller_config),
                    "XDG_CACHE_HOME": str(caller_home / ".cache"),
                    "XDG_DATA_HOME": str(caller_home / ".local/share"),
                    "XDG_STATE_HOME": str(caller_home / ".local/state"),
                    "PATH": f"{fake_bin}:{os.environ['PATH']}",
                },
            )
            detected = json.loads(result.stdout)
            self.assertFalse(caller_home.exists(), "detect no debe crear HOME/XDG del llamador")

    def test_detection_identifies_intel_without_matching_compatible_as_ati(self) -> None:
        outputs = {
            ("lspci", "-nn"): "00:02.0 VGA compatible controller [0300]: Intel Corporation UHD Graphics 620 [8086:5917] (rev 07)\n",
        }

        def fake_output(*args: str, timeout: float = 3.0) -> str:
            del timeout
            return outputs.get(tuple(args), "")

        with mock.patch.object(HOST_MODULE, "command_output", side_effect=fake_output):
            detected = HOST_MODULE.detect()
        self.assertEqual(detected["gpu_vendors"], ["intel"])

    def test_detection_identifies_mixed_gpu_vendors(self) -> None:
        cases = {
            "intel-nvidia": (
                "00:02.0 VGA compatible controller [0300]: Intel Corporation Iris Xe Graphics [8086:9a49] (rev 01)\n"
                "01:00.0 3D controller [0302]: NVIDIA Corporation GA107M [GeForce RTX 3050 Mobile] [10de:25a2] (rev a1)\n",
                ["intel", "nvidia"],
            ),
            "amd-nvidia": (
                "03:00.0 VGA compatible controller [0300]: Advanced Micro Devices, Inc. [AMD/ATI] Rembrandt [Radeon 680M] [1002:1681] (rev c9)\n"
                "04:00.0 3D controller [0302]: NVIDIA Corporation AD107M [GeForce RTX 4060 Max-Q / Mobile] [10de:28a0] (rev a1)\n",
                ["amd", "nvidia"],
            ),
            "intel-amd": (
                "00:02.0 VGA compatible controller [0300]: Intel Corporation UHD Graphics 630 [8086:3e92] (rev 02)\n"
                "01:00.0 Display controller [0380]: Advanced Micro Devices, Inc. [AMD/ATI] Navi 23 [Radeon RX 6600M] [1002:73ff] (rev c1)\n",
                ["amd", "intel"],
            ),
            "numeric-ids-ignore-localized-names": (
                "00:02.0 Controlador gráfico localizado [0301]: Fabricante desconocido [8086:46a6] (rev 0c)\n",
                ["intel"],
            ),
            "unknown": (
                "02:00.0 Display controller [0380]: Example Vendor Example GPU [1234:5678] (rev 01)\n",
                ["unknown"],
            ),
        }

        for name, (lspci, vendors) in cases.items():
            with self.subTest(name=name), mock.patch.object(
                HOST_MODULE,
                "command_output",
                side_effect=lambda *args, timeout=3.0: lspci if args == ("lspci", "-nn") else "",
            ):
                detected = HOST_MODULE.detect()
                self.assertEqual(detected["gpu_vendors"], vendors)
                plan = HOST_MODULE.resolve(ROOT, {"schema": 1, "bundles": []}, detected, True)
                expected_capabilities = ["gpu-nvidia"] if "nvidia" in vendors else []
                self.assertEqual(plan["capabilities"], expected_capabilities)
                self.assertEqual(plan["modules"].count("gpu-nvidia"), len(expected_capabilities))

    def test_detection_wpctl_fallback_ignores_streams_and_sources(self) -> None:
        wpctl_output = (
            "Audio\n"
            " ├─ Devices:\n"
            " │      42. alsa_card.pci-0000_07_00.1          [alsa]\n"
            " │      43. alsa_card.pci-0000_09_00.4          [bluez5]\n"
            " │\n"
            " ├─ Sinks:\n"
            " │  *   50. alsa_output.pci-0000_07_00.1.hdmi-stereo [vol: 0.40 MUTED]\n"
            " │\n"
            " ├─ Sources:\n"
            " │      51. alsa_input.pci-0000_09_00.4.analog-stereo [vol: 1.00]\n"
            " │\n"
            " ├─ Filters:\n"
            " │      52. filter.node\n"
            " │\n"
            " └─ Streams:\n"
            "        60. Brave\n"
            "             61. output_FL       > PHL 273V7:playback_FL\t[active]\n"
            "Video\n"
            " ├─ Devices:\n"
            " │      70. Integrated Camera [v4l2]\n"
            " ├─ Sinks:\n"
            " │      71. video.sink\n"
            "Settings\n"
            " └─ Default Configured Devices:\n"
            "        80. Audio/Sink alsa_output.default\n"
        )
        outputs = {
            ("wpctl", "status", "-n"): wpctl_output,
        }
        with mock.patch.object(
            HOST_MODULE,
            "command_output",
            side_effect=lambda *args, timeout=3.0: outputs.get(tuple(args), ""),
        ):
            detected = HOST_MODULE.detect()
        self.assertEqual(detected["audio"]["sinks"], ["alsa_output.pci-0000_07_00.1.hdmi-stereo"])
        self.assertEqual(
            detected["audio"]["cards"],
            ["alsa_card.pci-0000_07_00.1", "alsa_card.pci-0000_09_00.4"],
        )

    def test_detection_wpctl_fills_only_missing_pactl_list(self) -> None:
        outputs = {
            ("pactl", "-f", "json", "list", "sinks"): json.dumps(
                [{"name": "alsa_output.pci-0000_07_00.1.hdmi-stereo"}]
            ),
            ("pactl", "-f", "json", "list", "cards"): "",
            ("wpctl", "status", "-n"): (
                "Audio\n"
                " ├─ Devices:\n"
                " │      42. alsa_card.pci-0000_07_00.1 [alsa]\n"
                " ├─ Sinks:\n"
                " │  *   50. wpctl-ignored-sink [vol: 0.80]\n"
            ),
        }
        with mock.patch.object(
            HOST_MODULE,
            "command_output",
            side_effect=lambda *args, timeout=3.0: outputs.get(tuple(args), ""),
        ):
            detected = HOST_MODULE.detect()
        self.assertEqual(detected["audio"]["sinks"], ["alsa_output.pci-0000_07_00.1.hdmi-stereo"])
        self.assertEqual(detected["audio"]["cards"], ["alsa_card.pci-0000_07_00.1"])

    def test_detection_prefers_pactl_and_keeps_fingerprint_stable_across_bluetooth(self) -> None:
        base_sinks = [{"name": "alsa_output.pci-0000_07_00.1.hdmi-stereo"}]
        other_wired_sinks = [{"name": "alsa_output.pci-0000_07_00.1.hdmi-stereo-extra1"}]
        base_cards = [{"name": "alsa_card.pci-0000_07_00.1"}]
        bt_sinks = base_sinks + [
            {"name": "bluez_output.20_06_10_13_61_73.1"},
            {"name": "bluez_input.20:06:10:13:61:73"},
            {"name": "bluez_capture_internal.20:06:10:13:61:73"},
        ]
        bt_cards = base_cards + [{"name": "bluez_card.20_06_10_13_61_73"}]
        wpctl_noise = (
            "Audio\n"
            " ├─ Devices:\n"
            " │      42. alsa_card.pci-0000_07_00.1          [alsa]\n"
            " ├─ Sinks:\n"
            " │  *   50. wpctl-noise-sink [vol: 0.50]\n"
        )

        def run_detect(sinks: list[dict[str, str]], cards: list[dict[str, str]]) -> dict[str, object]:
            outputs = {
                ("pactl", "-f", "json", "list", "sinks"): json.dumps(sinks),
                ("pactl", "-f", "json", "list", "cards"): json.dumps(cards),
                ("wpctl", "status", "-n"): wpctl_noise,
            }
            with mock.patch.object(
                HOST_MODULE,
                "command_output",
                side_effect=lambda *args, timeout=3.0: outputs.get(tuple(args), ""),
            ):
                return HOST_MODULE.detect()

        without_bt = run_detect(base_sinks, base_cards)
        with_bt = run_detect(bt_sinks, bt_cards)
        different_wired = run_detect(other_wired_sinks, base_cards)
        self.assertEqual(without_bt["audio"]["sinks"], ["alsa_output.pci-0000_07_00.1.hdmi-stereo"])
        self.assertEqual(without_bt["audio"]["cards"], ["alsa_card.pci-0000_07_00.1"])
        self.assertIn("bluez_output.20_06_10_13_61_73.1", with_bt["audio"]["sinks"])
        self.assertIn("bluez_card.20_06_10_13_61_73", with_bt["audio"]["cards"])
        self.assertEqual(without_bt["fingerprint"], with_bt["fingerprint"])
        self.assertNotEqual(without_bt["fingerprint"], different_wired["fingerprint"])

    def test_read_only_resolve_rejects_invalid_rendered_preferences(self) -> None:
        invalid_hosts = {
            "monitor": '''schema = 1
bundles = []
[hardware]
[[hardware.displays]]
name = "eDP-1"
scale = 9
''',
            "layout": '''schema = 1
bundles = []
[input]
keyboard_layouts = ["english"]
''',
            "audio": '''schema = 1
bundles = []
[audio]
cycle = "yes"
''',
            "backup": '''schema = 1
bundles = ["backup"]
''',
            "unknown": '''schema = 1
bundles = []
[input]
keyboard_layouts = ["us"]
keybord_layouts = ["es"]
''',
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            for name, contents in invalid_hosts.items():
                with self.subTest(name=name):
                    host = root / f"{name}.toml"
                    host.write_text(contents, encoding="utf-8")
                    result = subprocess.run(
                        ["python3", str(TOOL), "--repo", str(ROOT), "resolve", "--host-config", str(host), "--capabilities", str(caps)],
                        text=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env={**os.environ, "XDG_STATE_HOME": str(root / "state"), "XDG_CONFIG_HOME": str(root / "config")},
                        check=False,
                    )
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertFalse((root / "state/dotfiles").exists())

    def test_qmd_paths_are_yaml_quoted_and_export_omits_hardware(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state, config = root / "state", root / "config"
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            env = {
                "XDG_STATE_HOME": str(state),
                "XDG_CONFIG_HOME": str(config),
                "PROJECT_ATLAS_ROOT": str(root / "Atlas # local"),
            }
            self.run_tool(
                "resolve", "--host-config", str(ROOT / "scripts/tests/fixtures/current-host.toml"),
                "--capabilities", str(caps), "--write", env=env,
            )
            qmd = (state / "dotfiles/staged/qmd/index.yml").read_text(encoding="utf-8")
            expected_atlas_path = json.dumps(str(root / "Atlas # local" / "docs"))
            self.assertNotIn("project-atlas:", qmd)
            exported_path = Path(self.run_tool(
                "export", "portable", "--host-config", str(ROOT / "scripts/tests/fixtures/current-host.toml"), env=env,
            ).stdout.strip())
            exported = exported_path.read_text(encoding="utf-8")
            self.assertIn('keyboard_layouts = ["us", "es"]', exported)
            for private_value in ("HDMI-A-1", "alsa_card", "ASUS TUF", "Logitech", "/mnt/backups/restic-desktop"):
                self.assertNotIn(private_value, exported)

    def test_laptop_touchpad_gesture_uses_lua_underscore_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": ["intel", "nvidia"], "has_internal_panel": true, "backlights": ["intel_backlight"]}', encoding="utf-8")
            plan = json.loads(self.run_tool("resolve", "--host-config", str(ROOT / "scripts/tests/fixtures/laptop-host.toml"), "--capabilities", str(caps), "--write", env={"XDG_STATE_HOME": str(root / "state"), "XDG_CONFIG_HOME": str(root / "config")}).stdout)
            self.assertIn("gpu-nvidia", plan["modules"])
            inputs = (root / "state/dotfiles/generated/hypr/config/inputs.lua").read_text(encoding="utf-8")
            monitors = (root / "state/dotfiles/generated/hypr/config/monitors.lua").read_text(encoding="utf-8")
            self.assertIn("tap_to_click = true", inputs)
            self.assertIn('hl.gesture({ fingers = 4, direction = "horizontal", action = "workspace" })', inputs)
            self.assertIn('name = "syna7db5:01-06cb:7db7-touchpad"', inputs)
            self.assertLess(monitors.index('output = ""'), monitors.index('output = "eDP-1"'))
            binds = (root / "state/dotfiles/generated/hypr/config/hardware-binds.lua").read_text(encoding="utf-8")
            self.assertIn("XF86MonBrightnessUp", binds)
            self.assertIn("XF86MonBrightnessDown", binds)

    def test_noctalia_overrides_are_local_validated_and_staged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text(
                """schema = 1
bundles = []

[noctalia.location]
auto_locate = false
latitude = 12.345678912345
longitude = -34.5
custom_schedule = true
sunrise = "06:15"
sunset = "21:45"

[noctalia.screen_recorder]
resolution = "2560x1440"
frame_rate = 75
""",
                encoding="utf-8",
            )
            caps = root / "caps.json"
            caps.write_text('{"schema": 1}', encoding="utf-8")
            state, config = root / "state", root / "config"
            plan = json.loads(self.run_tool(
                "resolve", "--host-config", str(host), "--capabilities", str(caps), "--write",
                env={"XDG_STATE_HOME": str(state), "XDG_CONFIG_HOME": str(config)},
            ).stdout)
            self.assertTrue(plan["noctalia_configured"])
            staged = (state / "dotfiles/staged/noctalia/zz-host-overrides.toml").read_text(encoding="utf-8")
            self.assertIn("auto_locate = false", staged)
            self.assertIn("resolution = \"2560x1440\"", staged)
            self.assertEqual(tomllib.loads(staged)["location"]["latitude"], 12.345678912345)
            invalid = host.read_text(encoding="utf-8").replace('sunrise = "06:15"', 'sunrise = "25:00"')
            host.write_text(invalid, encoding="utf-8")
            runtime = os.environ.copy()
            runtime.update({"XDG_STATE_HOME": str(state), "XDG_CONFIG_HOME": str(config), "PYTHONDONTWRITEBYTECODE": "1"})
            result = subprocess.run(
                ["python3", str(TOOL), "--repo", str(ROOT), "resolve", "--host-config", str(host), "--capabilities", str(caps)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=runtime, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("noctalia.location.sunrise", result.stderr)

    def test_noctalia_safe_defaults_are_valid_without_host_coordinates(self) -> None:
        plan = HOST_MODULE.resolve(ROOT, {}, {"schema": 1}, safe_defaults=True)
        self.assertFalse(plan["noctalia_configured"])
        self.assertFalse(plan["noctalia"]["location"]["auto_locate"])
        self.assertIsNone(HOST_MODULE.rendered_artifacts(plan)["noctalia"])

    def test_configure_round_trips_existing_host_without_erasing_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_bytes((ROOT / "scripts/tests/fixtures/current-host.toml").read_bytes())
            original = tomllib.loads(host.read_text(encoding="utf-8"))
            detected = {
                "schema": 1,
                "gpu_vendors": ["nvidia"],
                "monitors": [{"name": "HDMI-A-1"}, {"name": "HDMI-A-2"}],
                "inputs": [],
                "backlights": [],
            }
            args = argparse.Namespace(repo=str(ROOT), host_config=str(host), bundle=None, interactive=False)
            environment = {"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}
            with mock.patch.object(HOST_MODULE, "detect", return_value=detected), \
                    mock.patch.object(HOST_MODULE.sys.stdin, "isatty", return_value=False), \
                    mock.patch.dict(os.environ, environment):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(HOST_MODULE.cmd_configure(args), 0)
            restored = tomllib.loads(host.read_text(encoding="utf-8"))
            self.assertEqual(restored, original)
            self.assertEqual(restored["audio"]["default_sink"], "alsa_output.pci-0000_07_00.1.hdmi-stereo-extra1")
            self.assertEqual(restored["workspaces"]["split_after"], 4)

    def test_configure_enables_only_portable_defaults_implied_by_choices(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text(
                'schema = 1\nbundles = ["local-ai"]\n[input]\nkeyboard_layouts = ["us", "es"]\n',
                encoding="utf-8",
            )
            detected = {"schema": 1, "gpu_vendors": [], "monitors": [], "inputs": [], "backlights": []}
            args = argparse.Namespace(repo=str(ROOT), host_config=str(host), bundle=None, interactive=False)
            environment = {"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}
            with mock.patch.object(HOST_MODULE, "detect", return_value=detected), \
                    mock.patch.object(HOST_MODULE.sys.stdin, "isatty", return_value=False), \
                    mock.patch.dict(os.environ, environment):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(HOST_MODULE.cmd_configure(args), 0)
            configured = tomllib.loads(host.read_text(encoding="utf-8"))
            self.assertTrue(configured["input"]["toggle_layouts"])
            self.assertTrue(configured["input"]["local_dictation"])

    def test_interactive_configure_accepts_base_and_warns_when_displays_are_not_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text(
                'schema = 1\nbundles = ["gaming-core"]\n\n[input]\nkeyboard_layouts = ["us"]\n',
                encoding="utf-8",
            )
            args = argparse.Namespace(repo=str(ROOT), host_config=str(host), bundle=None, interactive=False)
            detected = {"schema": 1, "gpu_vendors": [], "inputs": [], "monitors": []}
            stderr = io.StringIO()
            with mock.patch.object(HOST_MODULE, "detect", return_value=detected), \
                    mock.patch.object(HOST_MODULE.sys.stdin, "isatty", return_value=True), \
                    mock.patch("builtins.input", side_effect=["base", "", "", "", "", "", "", ""]), \
                    mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}), \
                    contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HOST_MODULE.cmd_configure(args), 0)
            configured = tomllib.loads(host.read_text(encoding="utf-8"))
            self.assertEqual(configured["bundles"], [])
            self.assertFalse(configured["noctalia"]["location"]["auto_locate"])
            self.assertIn("Hyprland returned no displays", stderr.getvalue())

    def test_interactive_configure_records_noctalia_preferences_outside_git(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text('schema = 1\nbundles = []\n\n[input]\nkeyboard_layouts = ["us"]\n', encoding="utf-8")
            args = argparse.Namespace(repo=str(ROOT), host_config=str(host), bundle=None, interactive=False)
            detected = {"schema": 1, "gpu_vendors": [], "inputs": [], "monitors": []}
            answers = ["", "", "n", "12.345678912345", "-45.678912345678", "y", "06:10", "21:50", "2560x1440", "120"]
            with mock.patch.object(HOST_MODULE, "detect", return_value=detected), \
                    mock.patch.object(HOST_MODULE.sys.stdin, "isatty", return_value=True), \
                    mock.patch("builtins.input", side_effect=answers), \
                    mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}), \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(HOST_MODULE.cmd_configure(args), 0)
            configured = tomllib.loads(host.read_text(encoding="utf-8"))
            self.assertEqual(configured["noctalia"]["location"]["latitude"], 12.345678912345)
            self.assertEqual(configured["noctalia"]["screen_recorder"], {"resolution": "2560x1440", "frame_rate": 120})

    def test_noninteractive_configure_refuses_backup_without_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            original = 'schema = 1\nbundles = ["backup"]\n'
            host.write_text(original, encoding="utf-8")
            detected = {"schema": 1, "gpu_vendors": [], "monitors": [], "inputs": [], "backlights": []}
            args = argparse.Namespace(repo=str(ROOT), host_config=str(host), bundle=None, interactive=False)
            environment = {"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state")}
            with mock.patch.object(HOST_MODULE, "detect", return_value=detected), \
                    mock.patch.object(HOST_MODULE.sys.stdin, "isatty", return_value=False), \
                    mock.patch.dict(os.environ, environment):
                with self.assertRaisesRegex(ValueError, "backup.repository"):
                    HOST_MODULE.cmd_configure(args)
            self.assertEqual(host.read_text(encoding="utf-8"), original)

    def test_serialize_host_accepts_antigravity_provider_and_rejects_unknown(self) -> None:
        text = HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "ai": {"provider": "antigravity"}})
        self.assertIn('[ai]\nprovider = "antigravity"', text)
        t3_text = HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "ai": {"provider": "t3code", "clients": ["claude", "antigravity"]}})
        self.assertIn('[ai]\nprovider = "t3code"\nclients = ["claude", "antigravity"]', t3_text)
        grok_text = HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "ai": {"provider": "grokbot", "clients": ["claude", "antigravity"]}})
        self.assertIn('[ai]\nprovider = "grokbot"\nclients = ["claude", "antigravity"]', grok_text)
        with self.assertRaisesRegex(ValueError, "antigravity, claude, codex, t3code or grokbot"):
            HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "ai": {"provider": "invalid"}})
        with self.assertRaisesRegex(ValueError, "ai.clients"):
            HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "ai": {"clients": []}})

    def test_chezmoi_data_resolves_modes_bundles_and_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text(
                'schema = 1\nbundles = ["gaming-core", "backup"]\n\n[backup]\nrepository = "/tmp/restic-test"\n',
                encoding="utf-8",
            )
            caps = root / "caps.json"
            caps.write_text(json.dumps({"schema": 1, "gpu_vendors": ["nvidia"]}), encoding="utf-8")
            desktop = json.loads(self.run_tool(
                "chezmoi-data",
                env={
                    "DOTFILES_MODE": "desktop",
                    "DOTFILES_HOST_CONFIG": str(host),
                    "DOTFILES_CAPABILITIES_JSON": str(caps),
                },
            ).stdout)
            self.assertEqual(desktop["mode"], "desktop")
            self.assertEqual(desktop["bundles"], ["gaming-core", "backup"])
            self.assertTrue(desktop["gpu_nvidia"])
            self.assertEqual(desktop["ai_clients"], "claude,antigravity")
            excluded = HOST_MODULE.excluded_managed_paths(
                HOST_MODULE.load_contract(ROOT), ["gaming-core", "backup"], ["gpu-nvidia"]
            )
            self.assertNotIn(".local/bin/game-run", excluded)
            self.assertNotIn(".config/restic/dotfiles.paths", excluded)
            self.assertNotIn(".config/fish/functions/dgpu.fish", excluded)
            self.assertIn(".local/bin/gaming-launcher", excluded)
            self.assertIn(".local/bin/game-bench-report", excluded)
            self.assertIn(".config/noctalia/zz-productivity-extra.toml", excluded)

            host.write_text(
                'schema = 1\nbundles = []\n\n[ai]\nclients = ["claude", "antigravity", "codex"]\n',
                encoding="utf-8",
            )
            with_codex = json.loads(self.run_tool(
                "chezmoi-data",
                env={
                    "DOTFILES_MODE": "desktop",
                    "DOTFILES_HOST_CONFIG": str(host),
                    "DOTFILES_CAPABILITIES_JSON": str(caps),
                },
            ).stdout)
            self.assertEqual(with_codex["ai_clients"], "claude,antigravity,codex")

            ai_only = json.loads(self.run_tool(
                "chezmoi-data",
                env={"DOTFILES_MODE": "ai-only"},
            ).stdout)
            self.assertEqual(ai_only["mode"], "ai-only")
            self.assertEqual(ai_only["bundles"], [])
            self.assertFalse(ai_only["gpu_nvidia"])

            safe = json.loads(self.run_tool(
                "chezmoi-data",
                env={
                    "DOTFILES_MODE": "desktop",
                    "DOTFILES_HOST_CONFIG": str(root / "missing.toml"),
                    "DOTFILES_CAPABILITIES_JSON": str(caps),
                    "DOTFILES_SAFE_DEFAULTS": "1",
                },
            ).stdout)
            self.assertEqual(safe["mode"], "desktop")
            self.assertEqual(safe["bundles"], [])
            self.assertTrue(safe["gpu_nvidia"])

    def test_resolve_install_staged_installs_and_cleans_deselected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, state = root / "config", root / "state"
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            host = root / "host.toml"
            host.write_text(
                """schema = 1
bundles = ["backup", "productivity-extra"]

[backup]
repository = "/tmp/restic-test"

[noctalia.location]
auto_locate = false
latitude = 40.0
longitude = -3.0
custom_schedule = false
sunrise = "07:30"
sunset = "20:30"

[noctalia.screen_recorder]
resolution = "1920x1080"
frame_rate = 60
""",
                encoding="utf-8",
            )
            env = {"XDG_CONFIG_HOME": str(config), "XDG_STATE_HOME": str(state), "HOME": str(root / "home")}
            self.run_tool(
                "resolve", "--host-config", str(host), "--capabilities", str(caps),
                "--write", "--install-staged", env=env,
            )
            qmd = config / "qmd/index.yml"
            restic = config / "restic/repository"
            noctalia = config / "noctalia/zz-host-overrides.toml"
            for target in (qmd, restic, noctalia):
                self.assertTrue(target.is_file())
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)

            # A user-modified generated file must be preserved when deselected.
            qmd.write_text("user customized\n", encoding="utf-8")
            host.write_text("schema = 1\nbundles = []\n", encoding="utf-8")
            self.run_tool(
                "resolve", "--host-config", str(host), "--capabilities", str(caps),
                "--write", "--install-staged", env=env,
            )
            self.assertFalse(restic.exists())
            self.assertFalse(noctalia.exists())
            self.assertEqual(qmd.read_text(encoding="utf-8"), "user customized\n")

    def test_install_staged_configs_preserves_shared_parent_directory_modes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, state = root / "config", root / "state"
            noctalia_dir = config / "noctalia"
            restic_dir = config / "restic"
            noctalia_dir.mkdir(parents=True, exist_ok=True)
            restic_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(noctalia_dir, 0o755)
            os.chmod(restic_dir, 0o755)
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            host = root / "host.toml"
            host.write_text(
                """schema = 1
bundles = ["backup", "productivity-extra"]

[backup]
repository = "/tmp/restic-test"

[noctalia.location]
auto_locate = false
latitude = 40.0
longitude = -3.0
custom_schedule = false
sunrise = "07:30"
sunset = "20:30"

[noctalia.screen_recorder]
resolution = "1920x1080"
frame_rate = 60
""",
                encoding="utf-8",
            )
            env = {"XDG_CONFIG_HOME": str(config), "XDG_STATE_HOME": str(state), "HOME": str(root / "home")}
            self.run_tool(
                "resolve", "--host-config", str(host), "--capabilities", str(caps),
                "--write", "--install-staged", env=env,
            )
            self.assertEqual((noctalia_dir / "zz-host-overrides.toml").stat().st_mode & 0o777, 0o600)
            self.assertEqual((restic_dir / "repository").stat().st_mode & 0o777, 0o600)
            self.assertEqual((config / "qmd" / "index.yml").stat().st_mode & 0o777, 0o600)
            self.assertEqual(noctalia_dir.stat().st_mode & 0o777, 0o755)
            self.assertEqual(restic_dir.stat().st_mode & 0o777, 0o755)
            self.assertEqual((state / "dotfiles").stat().st_mode & 0o777, 0o700)
            self.assertEqual((config / "dotfiles").stat().st_mode & 0o777, 0o700)

    def test_managed_paths_in_dotfiles_toml_resolve_under_home(self) -> None:
        def strip_chezmoi_name(name: str, *, is_file: bool) -> str:
            if is_file and name.endswith(".tmpl"):
                name = name[:-5]
            prefixes = ("private_", "readonly_", "empty_", "executable_", "symlink_", "dot_")
            changed = True
            while changed:
                changed = False
                for prefix in prefixes:
                    if name.startswith(prefix):
                        name = ("." if prefix == "dot_" else "") + name[len(prefix):]
                        changed = True
                        break
            return name

        def exists_in_chezmoi(root: Path, rel: str) -> bool:
            parts = rel.split("/")
            current = root
            for idx, part in enumerate(parts):
                is_file = idx == len(parts) - 1
                if not current.is_dir():
                    return False
                matches = [
                    child for child in current.iterdir()
                    if strip_chezmoi_name(child.name, is_file=is_file) == part
                ]
                if not matches:
                    return False
                current = matches[0]
            return True

        contract = HOST_MODULE.load_contract(ROOT)
        home_root = ROOT / "home"
        declared = HOST_MODULE.excluded_managed_paths(contract, [], [])
        self.assertTrue(declared)
        missing = [rel for rel in declared if not exists_in_chezmoi(home_root, rel)]
        self.assertEqual(missing, [], f"managed_paths sin archivo fuente en home/: {missing}")

    def test_default_music_chat_and_scrolling_workspace_contracts(self) -> None:
        import re

        serialized = HOST_MODULE.serialize_host({"schema": 1, "bundles": [], "workspaces": {"chat": 4}})
        self.assertIn("[workspaces]\nchat = 4", serialized)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            host = root / "host.toml"
            host.write_text("schema = 1\nbundles = []\n\n[workspaces]\nchat = 4\n", encoding="utf-8")
            caps = root / "caps.json"
            caps.write_text('{"schema": 1, "gpu_vendors": []}', encoding="utf-8")
            state = root / "state"
            self.run_tool(
                "resolve", "--host-config", str(host), "--capabilities", str(caps), "--write",
                env={"XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(state)},
            )
            user_inputs = (state / "dotfiles/generated/hypr/config/user-inputs.lua").read_text(encoding="utf-8")
            self.assertIn("CHAT_WORKSPACE = 4", user_inputs)

            for invalid_value in ("0", "true"):
                bad_host = root / f"bad-{invalid_value}.toml"
                bad_host.write_text(
                    f"schema = 1\nbundles = []\n\n[workspaces]\nchat = {invalid_value}\n",
                    encoding="utf-8",
                )
                result = subprocess.run(
                    ["python3", str(TOOL), "--repo", str(ROOT), "resolve", "--host-config", str(bad_host), "--capabilities", str(caps)],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env={**os.environ, "XDG_STATE_HOME": str(root / "bad-state"), "XDG_CONFIG_HOME": str(root / "bad-config")},
                    check=False,
                )
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

        rules = (ROOT / "home/dot_config/hypr/config/windowrules.lua").read_text(encoding="utf-8")
        self.assertEqual(rules.count("MUSIC_WORKSPACE or 3"), 2)
        self.assertNotIn("MUSIC_WORKSPACE or 4", rules)
        self.assertIn('name = "route-whatsapp-web-to-chat"', rules)
        self.assertIn("workspace = tostring(CHAT_WORKSPACE or 4),", rules)
        match = re.search(
            r'name = "route-whatsapp-web-to-chat",\s*match = \{ initial_class = "([^"]+)" \}',
            rules,
        )
        self.assertIsNotNone(match)
        pattern = match.group(1).replace("\\\\", "\\")
        for app_class in (
            "brave-web.whatsapp.com__-Default",
            "chrome-web.whatsapp.com__-Default",
            "WebApp-WhatsApp6886",
        ):
            self.assertRegex(app_class, pattern)
        for unrelated in ("brave-browser", "google-chrome"):
            self.assertIsNone(re.search(pattern, unrelated))

        workspaces_lua = (ROOT / "home/dot_config/hypr/config/workspaces.lua").read_text(encoding="utf-8")
        self.assertIn("SCROLLING_WORKSPACE or 6", workspaces_lua)
        self.assertIn('name = "blood-suite-floating-panels"', rules)
        self.assertIn('initial_class = "^(agent-hub|cachy-cockpit|keybinds|context-deck|clip-vault|desk-pad)$"', rules)
        self.assertIn('name = "blood-suite-crisp-windows"', rules)
        self.assertIn('initial_class = "^(dotf-studio|blood-type)$"', rules)


if __name__ == "__main__":
    unittest.main()
