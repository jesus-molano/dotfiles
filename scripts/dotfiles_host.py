#!/usr/bin/env python3
"""Detecta y resuelve la composición local de dotfiles sin depender de HOME.

El script solamente escribe bajo XDG cuando el subcomando lo solicita. Su salida
JSON es estable para que el instalador y los tests puedan usar fixtures.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

SCHEMA = 1
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
SAFE_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_:-]*$")
SAFE_PLUGIN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PCI_DISPLAY_CLASS = re.compile(r"\[03[0-9a-fA-F]{2}\]:")
PCI_DEVICE_ID = re.compile(r"\[([0-9a-fA-F]{4}):[0-9a-fA-F]{4}\]")
PCI_GPU_VENDORS = {
    "1002": "amd",
    "10de": "nvidia",
    "8086": "intel",
}

# Algunos clientes de audio crean caches o archivos de configuración aunque se
# invoquen solo para consultar el hardware. La detección debe poder hablar con
# la sesión actual (XDG_RUNTIME_DIR se conserva), pero nunca debe dejar esos
# artefactos bajo el HOME/XDG del llamador.
DETECTION_COMMAND_ENV: dict[str, str] | None = None

BUNDLE_DETAILS: dict[str, tuple[str, str, str]] = {
    "gaming-core": ("g", "Steam, Gamescope, MangoHud y ajustes gaming", "󰊗"),
    "gaming-launchers": ("l", "Heroic, Lutris, Faugus y ProtonPlus", "󰯉"),
    "gaming-tools": ("t", "benchmarker y backups de partidas (Ludusavi)", "󰓅"),
    "backup": ("b", "backups cifrados con Restic y rclone", "󰁯"),
    "local-ai": ("a", "dictado local offline con Whisper (Vulkan)", "󰍬"),
    "productivity-extra": ("p", "CodexBar, qmd y práctica de mecanografía", "󰏖"),
}


def _load_tui_module() -> Any:
    tui_path = Path(__file__).resolve().parent / "dotf_tui.py"
    if not tui_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("dotf_tui", tui_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_TUI = _load_tui_module()


def xdg_path(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or os.path.expanduser(fallback)).expanduser()


def config_root() -> Path:
    return xdg_path("XDG_CONFIG_HOME", "~/.config") / "dotfiles"


def state_root() -> Path:
    return xdg_path("XDG_STATE_HOME", "~/.local/state") / "dotfiles"


def user_manager_available() -> bool:
    if not shutil.which("systemctl"):
        return False
    return subprocess.run(
        ["systemctl", "--user", "show-environment"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0


def host_path(value: str | None = None) -> Path:
    return Path(value).expanduser() if value else config_root() / "host.toml"


def capabilities_path() -> Path:
    return state_root() / "hardware" / "capabilities.json"


def plan_path() -> Path:
    return state_root() / "plans" / "resolved.json"


def repo_registry_path() -> Path:
    return config_root() / "repo"


def write_private(path: Path, contents: str, *, chmod_parent: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if chmod_parent:
        os.chmod(path.parent, 0o700)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(contents)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def command_output(*args: str, timeout: float = 3.0) -> str:
    executable = shutil.which(args[0])
    if not executable:
        return ""
    try:
        completed = subprocess.run((executable, *args[1:]), text=True, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, check=False, timeout=timeout,
                                   env=DETECTION_COMMAND_ENV)
    except subprocess.TimeoutExpired:
        return ""
    return completed.stdout if completed.returncode == 0 else ""


def detect() -> dict[str, Any]:
    global DETECTION_COMMAND_ENV
    previous_environment = DETECTION_COMMAND_ENV
    with tempfile.TemporaryDirectory(prefix="dotfiles-detect-") as temporary:
        root = Path(temporary)
        isolated_environment = os.environ.copy()
        for variable, directory in {
            "HOME": root / "home",
            "XDG_CONFIG_HOME": root / "config",
            "XDG_CACHE_HOME": root / "cache",
            "XDG_DATA_HOME": root / "data",
            "XDG_STATE_HOME": root / "state",
        }.items():
            directory.mkdir(mode=0o700)
            isolated_environment[variable] = str(directory)
        DETECTION_COMMAND_ENV = isolated_environment
        try:
            return detect_hardware()
        finally:
            DETECTION_COMMAND_ENV = previous_environment


def detect_hardware() -> dict[str, Any]:
    gpus: list[str] = []
    for line in command_output("lspci", "-nn").splitlines():
        if not PCI_DISPLAY_CLASS.search(line):
            continue
        device = PCI_DEVICE_ID.search(line)
        vendor_id = device.group(1).lower() if device else ""
        gpus.append(PCI_GPU_VENDORS.get(vendor_id, "unknown"))
    monitors: list[dict[str, str]] = []
    hypr = command_output("hyprctl", "monitors", "-j")
    if hypr:
        try:
            for monitor in json.loads(hypr):
                name = str(monitor.get("name", ""))
                if SAFE_NAME.fullmatch(name):
                    monitors.append({"name": name})
        except json.JSONDecodeError:
            pass
    backlights = [entry.name for entry in Path("/sys/class/backlight").glob("*") if entry.is_dir()]
    inputs: list[dict[str, str]] = []
    for node in Path("/sys/class/input").glob("input*/name"):
        try:
            name = node.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        lowered = name.lower()
        kind = "touchpad" if "touchpad" in lowered else "keyboard" if "keyboard" in lowered else "pointer"
        inputs.append({"class": kind, "name": name[:160]})
    audio_sinks: list[str] = []
    audio_cards: list[str] = []
    for command, destination in (("sinks", audio_sinks), ("cards", audio_cards)):
        raw = command_output("pactl", "-f", "json", "list", command)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            destination.extend(
                str(item["name"])[:160]
                for item in parsed
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            )
    need_sinks = not audio_sinks
    need_cards = not audio_cards
    if need_sinks or need_cards:
        wpctl = command_output("wpctl", "status", "-n")
        in_audio = False
        audio_section = ""
        for line in wpctl.splitlines():
            stripped = line.strip()
            heading = re.sub(r"^[^A-Za-z]+", "", stripped).lower()
            if heading == "audio":
                in_audio = True
                audio_section = ""
                continue
            if heading in ("video", "settings"):
                in_audio = False
                audio_section = ""
                continue
            if not in_audio:
                continue
            if heading.startswith("sinks:"):
                audio_section = "sinks" if need_sinks else ""
                continue
            if heading.startswith("devices:"):
                audio_section = "cards" if need_cards else ""
                continue
            # Reset on any other section header so streams and sources never pollute sinks.
            if heading.endswith(":"):
                audio_section = ""
                continue
            entry = re.search(r"(?:\*\s*)?[0-9]+\.\s+(.+)$", stripped)
            if entry and audio_section in ("sinks", "cards"):
                value = re.sub(r"\s+\[vol:.*$", "", entry.group(1)).strip()
                value = re.sub(r"\s+\[(?:alsa|bluez5)\]$", "", value).strip()[:160]
                if value:
                    (audio_sinks if audio_section == "sinks" else audio_cards).append(value)
    audio_sinks = sorted(set(audio_sinks))
    audio_cards = sorted(set(audio_cards))
    detected = {
        "schema": SCHEMA,
        "gpu_vendors": sorted(set(gpus)),
        "monitors": monitors,
        "has_internal_panel": any(item["name"].startswith("eDP") for item in monitors),
        "backlights": sorted(backlights),
        "batteries": sorted(item.name for item in Path("/sys/class/power_supply").glob("BAT*") if item.is_dir()),
        "inputs": sorted(inputs, key=lambda item: (item["class"], item["name"])),
        "pipewire": bool(shutil.which("wpctl")),
        "audio": {"sinks": audio_sinks, "cards": audio_cards},
    }
    detected["detected_at"] = int(time.time())
    # Exclude ephemeral Bluetooth audio endpoints so connecting headphones keeps the host fingerprint stable.
    stable_audio = {
        "sinks": [name for name in audio_sinks if not name.startswith(("bluez_output.", "bluez_input.", "bluez_capture_"))],
        "cards": [name for name in audio_cards if not name.startswith("bluez_card.")],
    }
    fingerprint_input = {key: value for key, value in detected.items() if key not in ("detected_at", "audio")}
    fingerprint_input["audio"] = stable_audio
    detected["fingerprint"] = hashlib.sha256(json.dumps(fingerprint_input, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return detected


def load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Configuración inválida: {path}")
    return data


def load_contract(repo: Path) -> dict[str, Any]:
    contract = load_toml(repo / "dotfiles.toml")
    if contract.get("schema") != SCHEMA:
        raise ValueError("dotfiles.toml tiene un esquema no compatible")
    return contract


def string_list(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) and SAFE_NAME.fullmatch(item) for item in value):
        raise ValueError(f"{label} debe ser una lista de identificadores seguros")
    return list(dict.fromkeys(value))


def managed_path_list(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{label} debe ser una lista de rutas relativas")
    paths: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item or item.startswith("/") or ".." in Path(item).parts or "\x00" in item:
            raise ValueError(f"{label} contiene una ruta no válida: {item!r}")
        paths.append(item)
    return list(dict.fromkeys(paths))


def excluded_managed_paths(
    contract: dict[str, Any],
    active_bundles: list[str],
    active_capabilities: list[str],
) -> list[str]:
    """Return managed HOME paths belonging to deselected bundles and inactive capabilities."""
    excluded: list[str] = []
    for name, bundle in contract.get("bundles", {}).items():
        if name not in active_bundles:
            excluded.extend(managed_path_list(bundle.get("managed_paths"), f"bundles.{name}.managed_paths"))
    for name, capability in contract.get("capabilities", {}).items():
        if name not in active_capabilities:
            excluded.extend(managed_path_list(capability.get("managed_paths"), f"capabilities.{name}.managed_paths"))
    return list(dict.fromkeys(excluded))


def compatibility_requirements(contract: dict[str, Any]) -> dict[str, dict[str, str]]:
    compatibility = contract.get("compatibility", {})
    if not isinstance(compatibility, dict):
        raise ValueError("compatibility debe ser una tabla")
    reject_unknown(compatibility, {"packages", "noctalia_plugins"}, "compatibility")
    packages = compatibility.get("packages", {})
    if not isinstance(packages, dict):
        raise ValueError("compatibility.packages debe ser una tabla")
    normalized: dict[str, dict[str, str]] = {}
    for package, requirement in packages.items():
        if not isinstance(package, str) or not SAFE_NAME.fullmatch(package):
            raise ValueError("compatibility.packages contiene un paquete no seguro")
        if not isinstance(requirement, dict):
            raise ValueError(f"compatibility.packages.{package} debe ser una tabla")
        reject_unknown(requirement, {"minimum", "stable_minimum", "source"}, f"compatibility.packages.{package}")
        minimum, stable_minimum, source = requirement.get("minimum"), requirement.get("stable_minimum"), requirement.get("source")
        if not isinstance(minimum, str) or not SAFE_VERSION.fullmatch(minimum):
            raise ValueError(f"Mínimo inválido para {package}")
        if stable_minimum is not None and (not isinstance(stable_minimum, str) or not SAFE_VERSION.fullmatch(stable_minimum)):
            raise ValueError(f"Mínimo estable inválido para {package}")
        if source not in ("native", "aur"):
            raise ValueError(f"Origen inválido para {package}")
        normalized[package] = {"minimum": minimum, "source": source}
        if stable_minimum is not None:
            normalized[package]["stable_minimum"] = stable_minimum
    return dict(sorted(normalized.items()))


def noctalia_plugin_requirements(contract: dict[str, Any]) -> dict[str, dict[str, Any]]:
    compatibility = contract.get("compatibility", {})
    if not isinstance(compatibility, dict):
        raise ValueError("compatibility debe ser una tabla")
    reject_unknown(compatibility, {"packages", "noctalia_plugins"}, "compatibility")
    plugins = compatibility.get("noctalia_plugins", {})
    if not isinstance(plugins, dict):
        raise ValueError("compatibility.noctalia_plugins debe ser una tabla")
    allowed_keys = {
        "label",
        "source",
        "policy",
        "minimum",
        "reviewed",
        "version",
        "repo_subdir",
        "local_dir",
        "optional_deploy",
    }
    normalized: dict[str, dict[str, Any]] = {}
    for plugin_id, requirement in plugins.items():
        if not isinstance(plugin_id, str) or not SAFE_PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("compatibility.noctalia_plugins contiene un ID no seguro")
        if not isinstance(requirement, dict):
            raise ValueError(f"compatibility.noctalia_plugins.{plugin_id} debe ser una tabla")
        reject_unknown(requirement, allowed_keys, f"compatibility.noctalia_plugins.{plugin_id}")

        label = requirement.get("label")
        source = requirement.get("source")
        policy = requirement.get("policy")
        if not isinstance(label, str) or not label.strip() or "\x00" in label:
            raise ValueError(f"Etiqueta inválida para plugin {plugin_id}")
        if source not in ("official", "community", "local"):
            raise ValueError(f"Origen inválido para plugin {plugin_id}")
        if policy not in ("minimum", "review", "local"):
            raise ValueError(f"Política inválida para plugin {plugin_id}")

        entry: dict[str, Any] = {"label": label.strip(), "source": source, "policy": policy}

        if policy == "minimum":
            if source not in ("official", "community"):
                raise ValueError(f"Plugin {plugin_id} con política minimum debe ser official o community")
            for forbidden in ("version", "reviewed", "local_dir"):
                if forbidden in requirement:
                    raise ValueError(f"Plugin {plugin_id} (minimum) no admite la clave {forbidden}")
            minimum = requirement.get("minimum")
            if not isinstance(minimum, str) or not SAFE_VERSION.fullmatch(minimum):
                raise ValueError(f"Mínimo inválido para plugin {plugin_id}")
            entry["minimum"] = minimum
        elif policy == "review":
            if source not in ("official", "community"):
                raise ValueError(f"Plugin {plugin_id} con política review debe ser official o community")
            for forbidden in ("version", "local_dir"):
                if forbidden in requirement:
                    raise ValueError(f"Plugin {plugin_id} (review) no admite la clave {forbidden}")
            minimum = requirement.get("minimum")
            reviewed = requirement.get("reviewed")
            if not isinstance(minimum, str) or not SAFE_VERSION.fullmatch(minimum):
                raise ValueError(f"Mínimo inválido para plugin {plugin_id}")
            if not isinstance(reviewed, str) or not SAFE_VERSION.fullmatch(reviewed):
                raise ValueError(f"Versión revisada inválida para plugin {plugin_id}")
            entry["minimum"] = minimum
            entry["reviewed"] = reviewed
        else:
            if source != "local":
                raise ValueError(f"Plugin {plugin_id} con política local debe tener source = 'local'")
            for forbidden in ("minimum", "reviewed"):
                if forbidden in requirement:
                    raise ValueError(f"Plugin {plugin_id} (local) no admite la clave {forbidden}")
            version = requirement.get("version")
            local_dir = requirement.get("local_dir")
            if not isinstance(version, str) or not SAFE_VERSION.fullmatch(version):
                raise ValueError(f"Versión inválida para plugin {plugin_id}")
            if not isinstance(local_dir, str) or not SAFE_PATH_SEGMENT.fullmatch(local_dir):
                raise ValueError(f"local_dir inválido para plugin {plugin_id}")
            entry["version"] = version
            entry["local_dir"] = local_dir

        if "repo_subdir" in requirement:
            repo_subdir = requirement["repo_subdir"]
            if not isinstance(repo_subdir, str) or not SAFE_PATH_SEGMENT.fullmatch(repo_subdir):
                raise ValueError(f"repo_subdir inválido para plugin {plugin_id}")
            entry["repo_subdir"] = repo_subdir

        if "optional_deploy" in requirement:
            optional_deploy = requirement["optional_deploy"]
            if not isinstance(optional_deploy, bool):
                raise ValueError(f"optional_deploy debe ser booleano para plugin {plugin_id}")
            entry["optional_deploy"] = optional_deploy

        normalized[plugin_id] = entry
    return dict(sorted(normalized.items()))


def reject_unknown(mapping: dict[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        raise ValueError(f"Claves desconocidas en {label}: {', '.join(unknown)}")


def toml_value(value: Any, label: str) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not value == value or value in (float("inf"), float("-inf")):
            raise ValueError(f"{label} no es un número finito")
        # repr() conserva el valor binario con la representación decimal mínima
        # que hace round-trip. `g` usa seis cifras por defecto y desplazaba
        # coordenadas o escalas precisas al reescribir host.toml.
        return repr(value)
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError(f"{label} contiene NUL")
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list) and all(isinstance(item, str) and "\x00" not in item for item in value):
        return json.dumps(value, ensure_ascii=False)
    raise ValueError(f"Tipo TOML no admitido en {label}")


def serialize_host(host: dict[str, Any]) -> str:
    reject_unknown(host, {"schema", "bundles", "hardware", "input", "workspaces", "audio", "backup", "noctalia", "ai"}, "host")
    lines = [f"schema = {SCHEMA}", "bundles = " + toml_value(string_list(host.get("bundles"), "bundles"), "bundles")]

    ai = host.get("ai", {})
    if not isinstance(ai, dict):
        raise ValueError("ai debe ser una tabla")
    reject_unknown(ai, {"provider", "clients"}, "ai")
    if ai.get("provider", "claude") not in {"antigravity", "claude", "codex", "t3code"}:
        raise ValueError("ai.provider debe ser antigravity, claude, codex o t3code")
    if "clients" in ai:
        clients = ai["clients"]
        if (not isinstance(clients, list) or not clients
                or any(not isinstance(item, str) or item not in {"claude", "antigravity", "codex"} for item in clients)
                or len(set(clients)) != len(clients)):
            raise ValueError("ai.clients debe ser una lista no vacía sin duplicados de claude, antigravity, codex")
    if ai:
        lines.extend(["", "[ai]"])
        if "provider" in ai:
            lines.append("provider = " + toml_value(ai["provider"], "ai.provider"))
        if "clients" in ai:
            lines.append("clients = " + toml_value(ai["clients"], "ai.clients"))

    hardware = host.get("hardware", {})
    if not isinstance(hardware, dict):
        raise ValueError("hardware debe ser una tabla")
    reject_unknown(hardware, {"displays"}, "hardware")
    lines.extend(["", "[hardware]"])
    displays = hardware.get("displays", [])
    if not isinstance(displays, list):
        raise ValueError("hardware.displays debe ser una lista")
    for index, display in enumerate(displays):
        if not isinstance(display, dict):
            raise ValueError("Pantalla inválida")
        keys = {"name", "role", "mode", "position", "scale", "vrr"}
        reject_unknown(display, keys, f"hardware.displays[{index}]")
        lines.extend(["", "[[hardware.displays]]"])
        for key in ("name", "role", "mode", "position", "scale", "vrr"):
            if key in display:
                lines.append(f"{key} = {toml_value(display[key], f'hardware.displays.{key}')}")

    input_config = host.get("input", {})
    if not isinstance(input_config, dict):
        raise ValueError("input debe ser una tabla")
    reject_unknown(input_config, {"keyboard_layouts", "toggle_layouts", "local_dictation", "touchpad", "gestures", "devices"}, "input")
    lines.extend(["", "[input]"])
    for key in ("keyboard_layouts", "toggle_layouts", "local_dictation"):
        if key in input_config:
            lines.append(f"{key} = {toml_value(input_config[key], f'input.{key}')}")
    for section, ordered_keys in (
        ("touchpad", ("tap_to_click", "natural_scroll", "disable_while_typing")),
        ("gestures", ("workspace_swipe", "fingers")),
    ):
        values = input_config.get(section)
        if values is None:
            continue
        if not isinstance(values, dict):
            raise ValueError(f"input.{section} debe ser una tabla")
        reject_unknown(values, set(ordered_keys), f"input.{section}")
        lines.extend(["", f"[input.{section}]"])
        for key in ordered_keys:
            if key in values:
                lines.append(f"{key} = {toml_value(values[key], f'input.{section}.{key}')}")
    devices = input_config.get("devices", [])
    if not isinstance(devices, list):
        raise ValueError("input.devices debe ser una lista")
    for index, device in enumerate(devices):
        if not isinstance(device, dict):
            raise ValueError("Dispositivo de entrada inválido")
        reject_unknown(device, {"name", "accel_profile"}, f"input.devices[{index}]")
        lines.extend(["", "[[input.devices]]"])
        for key in ("name", "accel_profile"):
            if key in device:
                lines.append(f"{key} = {toml_value(device[key], f'input.devices.{key}')}")

    workspaces = host.get("workspaces")
    if workspaces is not None:
        if not isinstance(workspaces, dict):
            raise ValueError("workspaces debe ser una tabla")
        reject_unknown(workspaces, {"left", "right", "split_after", "music", "chat", "scrolling", "icons"}, "workspaces")
        lines.extend(["", "[workspaces]"])
        for key in ("left", "right", "split_after", "music", "chat", "scrolling"):
            if key in workspaces:
                lines.append(f"{key} = {toml_value(workspaces[key], f'workspaces.{key}')}")
        icons = workspaces.get("icons")
        if icons is not None:
            if not isinstance(icons, dict):
                raise ValueError("workspaces.icons debe ser una tabla")
            lines.extend(["", "[workspaces.icons]"])
            for key, value in sorted(icons.items(), key=lambda item: int(item[0]) if str(item[0]).isdigit() else 1000):
                if not isinstance(key, str) or not key.isdigit():
                    raise ValueError("Clave de icono de workspace inválida")
                lines.append(f"{toml_value(key, 'workspaces.icons')} = {toml_value(value, 'workspaces.icons')}")

    for section, ordered_keys in (
        ("audio", ("cycle", "ensure_on_start", "auto_route", "card", "base_profile", "secondary_profile", "sink_prefix", "base_sink", "secondary_sink", "default_profile", "default_sink", "preferred_sink_prefix")),
        ("backup", ("repository",)),
    ):
        values = host.get(section)
        if values is None:
            continue
        if not isinstance(values, dict):
            raise ValueError(f"{section} debe ser una tabla")
        reject_unknown(values, set(ordered_keys), section)
        lines.extend(["", f"[{section}]"])
        for key in ordered_keys:
            if key in values:
                lines.append(f"{key} = {toml_value(values[key], f'{section}.{key}')}")

    noctalia = host.get("noctalia")
    if noctalia is not None:
        normalize_noctalia_preferences(noctalia)
        lines.extend(["", "[noctalia]"])
        for section, ordered_keys in (
            ("location", ("auto_locate", "latitude", "longitude", "custom_schedule", "sunrise", "sunset")),
            ("screen_recorder", ("resolution", "frame_rate")),
        ):
            values = noctalia.get(section)
            if values is None:
                continue
            lines.extend(["", f"[noctalia.{section}]"])
            for key in ordered_keys:
                if key in values:
                    lines.append(f"{key} = {toml_value(values[key], f'noctalia.{section}.{key}')}")
    return "\n".join(lines) + "\n"


def without_retired_rgb(host: dict[str, Any]) -> dict[str, Any]:
    """Accept the former RGB preferences long enough to migrate old hosts."""
    normalized = copy.deepcopy(host)
    normalized.pop("rgb", None)
    bundles = normalized.get("bundles")
    if isinstance(bundles, list):
        normalized["bundles"] = [item for item in bundles if item != "rgb-openrgb"]
    return normalized


def normalize_noctalia_preferences(noctalia: Any) -> dict[str, dict[str, Any]]:
    """Validate local Noctalia preferences and fill portable safe defaults."""
    if not isinstance(noctalia, dict):
        raise ValueError("noctalia debe ser una tabla")
    reject_unknown(noctalia, {"location", "screen_recorder"}, "noctalia")
    defaults: dict[str, dict[str, Any]] = {
        "location": {
            "auto_locate": False,
            "latitude": 0.0,
            "longitude": 0.0,
            "custom_schedule": False,
            "sunrise": "07:30",
            "sunset": "20:30",
        },
        "screen_recorder": {"resolution": "1920x1080", "frame_rate": 60},
    }
    normalized = copy.deepcopy(defaults)
    for section, allowed in (
        ("location", set(defaults["location"])),
        ("screen_recorder", set(defaults["screen_recorder"])),
    ):
        values = noctalia.get(section, {})
        if not isinstance(values, dict):
            raise ValueError(f"noctalia.{section} debe ser una tabla")
        reject_unknown(values, allowed, f"noctalia.{section}")
        normalized[section].update(values)
    location = normalized["location"]
    for key in ("auto_locate", "custom_schedule"):
        if not isinstance(location[key], bool):
            raise ValueError(f"noctalia.location.{key} debe ser booleano")
    for key, minimum, maximum in (("latitude", -90, 90), ("longitude", -180, 180)):
        value = location[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value == value or value in (float("inf"), float("-inf")) or not minimum <= value <= maximum:
            raise ValueError(f"noctalia.location.{key} debe estar entre {minimum} y {maximum}")
    for key in ("sunrise", "sunset"):
        value = location[key]
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise ValueError(f"noctalia.location.{key} debe tener formato HH:MM")
    recorder = normalized["screen_recorder"]
    resolution = recorder["resolution"]
    if not isinstance(resolution, str) or not re.fullmatch(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}", resolution):
        raise ValueError("noctalia.screen_recorder.resolution debe tener formato ANCHOxALTO")
    width, height = (int(value) for value in resolution.split("x"))
    if not 320 <= width <= 16384 or not 240 <= height <= 16384:
        raise ValueError("noctalia.screen_recorder.resolution está fuera de rango")
    frame_rate = recorder["frame_rate"]
    if isinstance(frame_rate, bool) or not isinstance(frame_rate, int) or not 1 <= frame_rate <= 240:
        raise ValueError("noctalia.screen_recorder.frame_rate debe estar entre 1 y 240")
    return normalized


def read_capabilities(path: Path | None = None) -> dict[str, Any]:
    candidate = path or capabilities_path()
    try:
        raw = json.loads(candidate.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        raise ValueError("capabilities.json tiene un esquema no compatible")
    return raw


def resolve(repo: Path, host: dict[str, Any], capabilities: dict[str, Any], safe_defaults: bool) -> dict[str, Any]:
    contract = load_contract(repo)
    if host and host.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("host.toml tiene un esquema no compatible")
    host = without_retired_rgb(host)
    if host:
        serialize_host(host)
    bundles = string_list(host.get("bundles") if host else [], "bundles")
    hardware = host.get("hardware", {}) if host else {}
    if not isinstance(hardware, dict):
        raise ValueError("hardware debe ser una tabla")
    capability_names: list[str] = []
    known_bundles = contract.get("bundles", {})
    known_capabilities = contract.get("capabilities", {})
    for name, capability in known_capabilities.items():
        if not isinstance(capability, dict):
            continue
        key, expected = capability.get("detector_key"), capability.get("detector_value")
        observed = capabilities.get(key, [])
        if isinstance(key, str) and expected in observed:
            capability_names.append(name)
    unknown = sorted(set(bundles) - set(known_bundles))
    if unknown:
        raise ValueError("Identificadores desconocidos: " + ", ".join(unknown))

    modules = list(contract["base"]["modules"])
    selected_scopes = {"base"}
    for name in capability_names:
        modules.extend(known_capabilities[name].get("modules", []))
    for name in bundles:
        bundle = known_bundles[name]
        required = string_list(bundle.get("requires"), f"bundles.{name}.requires")
        unavailable = [item for item in required if not capabilities.get(item, False)]
        if unavailable:
            raise ValueError(f"El bundle {name} requiere: {', '.join(unavailable)}")
        modules.extend(bundle.get("modules", []))
        selected_scopes.add("bundle:" + name)
    modules = list(dict.fromkeys(modules))
    for module in modules:
        if not SAFE_NAME.fullmatch(module):
            raise ValueError(f"Nombre de módulo inválido: {module}")
    stale = not bool(capabilities)
    plan = {
        "schema": SCHEMA,
        "repo": str(repo),
        "modules": modules,
        "bundles": bundles,
        "capabilities": capability_names,
        "package_scopes": sorted(selected_scopes),
        "compatibility": {
            "packages": compatibility_requirements(contract),
            "noctalia_plugins": noctalia_plugin_requirements(contract),
        },
        "safe_defaults": safe_defaults,
        "stale_capabilities": stale,
        "hardware": host.get("hardware", {}) if host else {},
        "input": host.get("input", {}) if host else {},
        "workspaces": host.get("workspaces", {}) if host else {},
        "audio": host.get("audio", {}) if host else {},
        "backup": host.get("backup", {}) if host else {},
        "noctalia": normalize_noctalia_preferences(host.get("noctalia", {})),
        "noctalia_configured": bool(host and "noctalia" in host),
        "hardware_facts": {
            "has_internal_panel": capabilities.get("has_internal_panel") is True,
            "backlights": [item for item in capabilities.get("backlights", []) if isinstance(item, str) and SAFE_NAME.fullmatch(item)],
        },
    }
    # All read-only resolution paths validate the same renderers used by apply.
    # This prevents package installation from starting with an invalid host.
    rendered_artifacts(plan)
    plan["hash"] = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return plan


def lua_string(value: str) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Cadena Lua inválida")
    return json.dumps(value, ensure_ascii=False)


def generated_hypr(plan: dict[str, Any]) -> dict[str, str]:
    hardware = plan.get("hardware", {})
    displays = hardware.get("displays", [])
    if not isinstance(displays, list):
        raise ValueError("hardware.displays debe ser una lista")
    facts = plan.get("hardware_facts", {})
    if not isinstance(facts, dict):
        facts = {}
    monitor_lines = ["-- Generated by dotfiles_host.py. Do not edit."]
    for display in displays:
        if not isinstance(display, dict):
            raise ValueError("Pantalla inválida")
        name = str(display.get("name", ""))
        if not SAFE_NAME.fullmatch(name):
            raise ValueError("Nombre de pantalla inválido")
        mode = str(display.get("mode", "preferred"))
        scale = display.get("scale", 1)
        if mode != "preferred" and not re.fullmatch(r"[0-9]{2,5}x[0-9]{2,5}@[0-9]+(?:\.[0-9]+)?", mode):
            raise ValueError("Modo de pantalla inválido")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 0.5 <= scale <= 4:
            raise ValueError("Escala de pantalla inválida")
        position = str(display.get("position", "auto"))
        if position != "auto" and not re.fullmatch(r"-?[0-9]{1,5}x-?[0-9]{1,5}", position):
            raise ValueError("Posición de pantalla inválida")
        if "vrr" in display and not isinstance(display["vrr"], bool):
            raise ValueError("VRR de pantalla inválido")
        vrr = "true" if display.get("vrr") is True else "false"
        monitor_lines.append(
            "hl.monitor({ output = " + lua_string(name) + ", mode = " + lua_string(mode) +
            ", position = " + lua_string(position) + ", scale = " + lua_string(format(scale, "g")) +
            ", vrr = " + vrr + " })"
        )
    fallback_monitor = 'hl.monitor({ output = "", mode = "preferred", position = "auto", scale = "1", vrr = false })'
    has_internal_panel = facts.get("has_internal_panel") is True or any(
        isinstance(display, dict) and str(display.get("name", "")).startswith(("eDP", "LVDS", "DSI"))
        for display in displays
    )
    if has_internal_panel:
        # Keep the generic rule before the internal panel override. This
        # preserves the laptop's non-default scale when Hyprland matches both.
        monitor_lines.insert(1, fallback_monitor)
    else:
        monitor_lines.append(fallback_monitor)
    audio_config = plan.get("audio", {})
    if isinstance(audio_config, dict) and audio_config.get("auto_route") is True:
        monitor_lines.append("hl.on('hyprland.start', function() hl.exec_cmd('systemctl --user start audio-route-manager.service') end)")
    elif isinstance(audio_config, dict) and audio_config.get("ensure_on_start") is True:
        monitor_lines.append("hl.on('hyprland.start', function() hl.exec_cmd('ensure-configured-audio') end)")
    user_input = plan.get("input", {})
    if not isinstance(user_input, dict):
        raise ValueError("input debe ser una tabla")
    keyboard = user_input.get("keyboard_layouts", ["us"])
    if not isinstance(keyboard, list) or not keyboard or not all(isinstance(x, str) and re.fullmatch(r"[a-z]{2}(?:,[a-z]{2})*", x) for x in keyboard):
        raise ValueError("keyboard_layouts inválido")
    layout = ",".join(keyboard)
    input_lines = [
        "-- Generated by dotfiles_host.py. Do not edit.",
        "hl.config({ input = { follow_mouse = 0, mouse_refocus = false, repeat_delay = 300, repeat_rate = 40 } })",
    ]
    touchpad = user_input.get("touchpad", {})
    if not isinstance(touchpad, dict):
        raise ValueError("input.touchpad debe ser una tabla")
    allowed = {"tap_to_click": "tap_to_click", "natural_scroll": "natural_scroll", "disable_while_typing": "disable_while_typing"}
    rendered = []
    for key, lua_key in allowed.items():
        if key in touchpad:
            if not isinstance(touchpad[key], bool):
                raise ValueError(f"input.touchpad.{key} debe ser booleano")
            rendered.append(f"{lua_key} = {str(touchpad[key]).lower()}")
    if rendered:
        input_lines.append("hl.config({ input = { touchpad = { " + ", ".join(rendered) + " } } })")
    gestures = user_input.get("gestures", {})
    if gestures is not None and not isinstance(gestures, dict):
        raise ValueError("input.gestures debe ser una tabla")
    if isinstance(gestures, dict) and "workspace_swipe" in gestures and not isinstance(gestures["workspace_swipe"], bool):
        raise ValueError("input.gestures.workspace_swipe debe ser booleano")
    if isinstance(gestures, dict) and gestures.get("workspace_swipe") is True:
        fingers = gestures.get("fingers", 4)
        if not isinstance(fingers, int) or not 3 <= fingers <= 5:
            raise ValueError("input.gestures.fingers debe estar entre 3 y 5")
        input_lines.append('hl.gesture({ fingers = ' + str(fingers) + ', direction = "horizontal", action = "workspace" })')
    devices = user_input.get("devices", [])
    if not isinstance(devices, list):
        raise ValueError("input.devices debe ser una lista")
    for device in devices:
        if not isinstance(device, dict) or not isinstance(device.get("name"), str):
            raise ValueError("Dispositivo de entrada inválido")
        name, accel = device["name"], device.get("accel_profile")
        if not name or len(name) > 160 or any(character in name for character in "\r\n\x00") or not isinstance(accel, str) or accel not in ("flat", "adaptive"):
            raise ValueError("Dispositivo de entrada inválido")
        input_lines.append("hl.device({ name = " + lua_string(name) + ", accel_profile = " + lua_string(accel) + " })")
    workspaces = plan.get("workspaces", {})
    if not isinstance(workspaces, dict):
        raise ValueError("workspaces debe ser una tabla")
    split_after = workspaces.get("split_after")
    left, right = workspaces.get("left"), workspaces.get("right")
    workspace_policy_present = any(key in workspaces for key in ("left", "right", "split_after"))
    if all(isinstance(item, str) and SAFE_NAME.fullmatch(item) for item in (left, right)) and isinstance(split_after, int) and not isinstance(split_after, bool) and 1 <= split_after <= 8:
        policy = "{ left = " + lua_string(left) + ", right = " + lua_string(right) + ", split_after = " + str(split_after) + " }"
    elif workspace_policy_present:
        raise ValueError("workspaces requiere left, right y split_after válidos")
    else:
        policy = "nil"
    user_lines = ["-- Generated by dotfiles_host.py. Do not edit.", "WORKSPACE_MONITOR_POLICY = " + policy,
                  "hl.config({ input = { kb_layout = " + lua_string(layout) + " } })"]
    icons = workspaces.get("icons", {})
    if not isinstance(icons, dict) or not all(isinstance(key, str) and key.isdigit() and 1 <= int(key) <= 99 and isinstance(value, str) and "\x00" not in value for key, value in icons.items()):
        raise ValueError("workspaces.icons inválido")
    if icons:
        rendered_icons = ", ".join("[" + key + "] = " + lua_string(value) for key, value in sorted(icons.items(), key=lambda item: int(item[0])))
        user_lines.append("WORKSPACE_ICON_OVERRIDES = { " + rendered_icons + " }")
    for source, lua_name in (("music", "MUSIC_WORKSPACE"), ("chat", "CHAT_WORKSPACE"), ("scrolling", "SCROLLING_WORKSPACE")):
        value = workspaces.get(source)
        if source in workspaces and (not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 99):
            raise ValueError(f"workspaces.{source} inválido")
        if isinstance(value, int):
            user_lines.append(lua_name + " = " + str(value))
    for boolean_key in ("toggle_layouts", "local_dictation"):
        if boolean_key in user_input and not isinstance(user_input[boolean_key], bool):
            raise ValueError(f"input.{boolean_key} debe ser booleano")
    if user_input.get("toggle_layouts") is True and len(keyboard) > 1:
        user_lines.append('HYPR_BIND("SUPER + Space", hl.dsp.exec_cmd("hyprctl switchxkblayout all next"), { description = "Toggle English and Spanish keyboard" })')
    if "local-ai" in plan.get("bundles", []) and user_input.get("local_dictation") is True:
        user_lines.append('HYPR_BIND("CONTROL + ALT + SUPER + SHIFT + R", hl.dsp.exec_cmd("local-dictation toggle --paste"), { description = "Toggle local dictation" })')
    audio = plan.get("audio", {})
    if not isinstance(audio, dict):
        raise ValueError("audio debe ser una tabla")
    for boolean_key in ("cycle", "ensure_on_start", "auto_route"):
        if boolean_key in audio and not isinstance(audio[boolean_key], bool):
            raise ValueError(f"audio.{boolean_key} debe ser booleano")
    if audio.get("auto_route") is True and not audio.get("preferred_sink_prefix"):
        raise ValueError("audio.auto_route requiere audio.preferred_sink_prefix")
    bind_lines = ["-- Generated by dotfiles_host.py. Do not edit."]
    if isinstance(facts, dict) and facts.get("backlights"):
        bind_lines.extend([
            'HYPR_BIND("XF86MonBrightnessUp", hl.dsp.exec_cmd("noctalia msg brightness-up"), { description = "Increase brightness", locked = true, repeating = true })',
            'HYPR_BIND("XF86MonBrightnessDown", hl.dsp.exec_cmd("noctalia msg brightness-down"), { description = "Decrease brightness", locked = true, repeating = true })',
        ])
    return {
        "monitors.lua": "\n".join(monitor_lines) + "\n",
        "inputs.lua": "\n".join(input_lines) + "\n",
        "user-inputs.lua": "\n".join(user_lines) + "\n",
        "hardware-binds.lua": "\n".join(bind_lines) + "\n",
    }


def rendered_audio(plan: dict[str, Any]) -> str | None:
    audio = plan.get("audio", {})
    if not isinstance(audio, dict):
        raise ValueError("audio debe ser una tabla")
    if not audio:
        return None
    allowed = {
        "card": "DOTFILES_AUDIO_CARD", "base_profile": "DOTFILES_AUDIO_BASE_PROFILE", "secondary_profile": "DOTFILES_AUDIO_SECONDARY_PROFILE",
        "sink_prefix": "DOTFILES_AUDIO_SINK_PREFIX", "base_sink": "DOTFILES_AUDIO_BASE_SINK", "secondary_sink": "DOTFILES_AUDIO_SECONDARY_SINK",
        "default_profile": "DOTFILES_AUDIO_DEFAULT_PROFILE", "default_sink": "DOTFILES_AUDIO_DEFAULT_SINK",
        "preferred_sink_prefix": "DOTFILES_AUDIO_PREFERRED_SINK_PREFIX",
    }
    lines = ["# Generated by dotfiles_host.py. Do not edit."]
    for source, destination in allowed.items():
        value = audio.get(source)
        if value is None:
            continue
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", value):
            raise ValueError(f"audio.{source} inválido")
        lines.append(destination + "=" + value)
    return "\n".join(lines) + "\n"


def rendered_qmd(plan: dict[str, Any]) -> str | None:
    if "productivity-extra" not in plan.get("bundles", []):
        return None
    template = Path(plan["repo"]) / "templates" / "qmd" / "index.yml.in"
    if not template.is_file():
        raise ValueError("Falta la plantilla QMD")
    return template.read_text(encoding="utf-8").replace(
        "__DOTFILES_REPO__/docs", json.dumps(str(Path(plan["repo"]) / "docs"), ensure_ascii=False)
    )


def rendered_backup_repository(plan: dict[str, Any]) -> str | None:
    backup = plan.get("backup", {})
    if not isinstance(backup, dict):
        raise ValueError("backup debe ser una tabla")
    if "backup" not in plan.get("bundles", []):
        return None
    if not isinstance(backup.get("repository"), str):
        raise ValueError("El bundle backup requiere backup.repository en host.toml")
    repository = backup["repository"].strip()
    if not repository or len(repository) > 2048 or any(character in repository for character in "\x00\n\r"):
        raise ValueError("backup.repository debe ser un destino Restic no vacío y de una sola línea")
    return repository + "\n"


def rendered_noctalia_overrides(plan: dict[str, Any]) -> str | None:
    if plan.get("noctalia_configured") is not True:
        return None
    noctalia = normalize_noctalia_preferences(plan.get("noctalia", {}))
    template = Path(plan["repo"]) / "templates" / "noctalia" / "host-overrides.toml"
    if not template.is_file():
        raise ValueError("Falta la plantilla de overrides de Noctalia")
    rendered = template.read_text(encoding="utf-8")
    replacements = {
        "auto_locate": toml_value(noctalia["location"]["auto_locate"], "noctalia.location.auto_locate"),
        "latitude": toml_value(noctalia["location"]["latitude"], "noctalia.location.latitude"),
        "longitude": toml_value(noctalia["location"]["longitude"], "noctalia.location.longitude"),
        "custom_schedule": toml_value(noctalia["location"]["custom_schedule"], "noctalia.location.custom_schedule"),
        "sunrise": toml_value(noctalia["location"]["sunrise"], "noctalia.location.sunrise"),
        "sunset": toml_value(noctalia["location"]["sunset"], "noctalia.location.sunset"),
        "frame_rate": toml_value(noctalia["screen_recorder"]["frame_rate"], "noctalia.screen_recorder.frame_rate"),
        "resolution": toml_value(noctalia["screen_recorder"]["resolution"], "noctalia.screen_recorder.resolution"),
    }
    for key, value in replacements.items():
        rendered, replacements_count = re.subn(rf"(?m)^{re.escape(key)}\s*=\s*.*$", f"{key} = {value}", rendered)
        if replacements_count != 1:
            raise ValueError(f"La plantilla de Noctalia no contiene una única clave {key}")
    return rendered


def rendered_artifacts(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "hypr": generated_hypr(plan),
        "audio": rendered_audio(plan),
        "qmd": rendered_qmd(plan),
        "restic": rendered_backup_repository(plan),
        "noctalia": rendered_noctalia_overrides(plan),
    }


def write_plan_and_hypr(plan: dict[str, Any]) -> None:
    artifacts = rendered_artifacts(plan)
    write_private(plan_path(), json.dumps(plan, indent=2, sort_keys=True) + "\n")
    directory = state_root() / "generated" / "hypr" / "config"
    for name, contents in artifacts["hypr"].items():
        write_private(directory / name, contents)
    for key, path in (
        ("audio", state_root() / "generated" / "audio.conf"),
        ("qmd", state_root() / "staged" / "qmd" / "index.yml"),
        ("restic", state_root() / "staged" / "restic" / "repository"),
        ("noctalia", state_root() / "staged" / "noctalia" / "zz-host-overrides.toml"),
    ):
        contents = artifacts[key]
        if contents is None:
            path.unlink(missing_ok=True)
        else:
            write_private(path, contents)


def repository(value: str | None) -> Path:
    if value:
        repo = Path(value).expanduser().resolve()
    else:
        repo = Path(__file__).resolve().parent.parent
    if not (repo / "dotfiles.toml").is_file():
        raise ValueError(f"No es un checkout de dotfiles: {repo}")
    return repo


def cmd_detect(args: argparse.Namespace) -> int:
    detected = detect()
    if args.write:
        write_private(capabilities_path(), json.dumps(detected, indent=2, sort_keys=True) + "\n")
    print(json.dumps(detected, indent=2, sort_keys=True))
    return 0


def gum_available() -> bool:
    return shutil.which("gum") is not None and sys.stdin.isatty() and sys.stdout.isatty()


def tui_available() -> bool:
    return _TUI is not None and sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()


def _gum_env() -> dict[str, str]:
    env = dict(os.environ)
    if _TUI is not None:
        env.update(_TUI.gum_theme_env())
    return env


def prompt_confirm(message: str, default: bool = False) -> bool:
    if tui_available():
        result = _TUI.confirm(message, default=default)
        if result is None:
            raise ValueError("Configuración cancelada por el usuario.")
        return result
    if gum_available():
        cmd = [
            "gum",
            "confirm",
            "--default=" + ("true" if default else "false"),
            "--affirmative=Sí",
            "--negative=No",
            message,
        ]
        res = subprocess.run(cmd, env=_gum_env(), check=False)
        return res.returncode == 0
    suffix = "S/n" if default else "s/N"
    while True:
        answer = input(f"{message} [{suffix}]: ").strip().lower()
        if answer == "":
            return default
        if answer in ("s", "si", "sí", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Respuesta inválida. Usa s o n.", file=sys.stderr)


def prompt_input(label: str, default: str = "") -> str:
    if gum_available():
        cmd = ["gum", "input", "--prompt", f"{label}: ", f"--value={default}"]
        res = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, env=_gum_env(), check=False)
        if res.returncode != 0:
            raise ValueError("Configuración cancelada por el usuario.")
        return res.stdout.rstrip("\n")
    suffix = f" [{default}]" if default else ""
    answer = input(f"{label}{suffix}: ").strip()
    return answer if answer else default


def prompt_bundles(available: list[str], current: list[str]) -> list[str]:
    if tui_available():
        preferred = {name: meta[0] for name, meta in BUNDLE_DETAILS.items()}
        keys = _TUI.assign_unique_keys([(item, item) for item in available], preferred=preferred)
        items = []
        for item, key in zip(available, keys):
            _, description, icon = BUNDLE_DETAILS.get(item, ("", "", ""))
            items.append(_TUI.MenuItem(key=key, value=item, label=item, description=description, icon=icon))
        chosen = _TUI.multiselect(
            items,
            selected=current,
            header="Bundles opcionales (letra/Espacio para marcar, Enter para confirmar)",
        )
        if chosen is None:
            raise ValueError("Configuración cancelada por el usuario.")
        return string_list(chosen, "bundles")
    if gum_available():
        cmd = ["gum", "choose", "--no-limit", "--header", "Bundles opcionales (Espacio para marcar, Enter para confirmar):"]
        for item in current:
            if item in available:
                cmd.extend(["--selected", item])
        cmd.extend(available)
        res = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, env=_gum_env(), check=False)
        if res.returncode != 0:
            raise ValueError("Configuración cancelada por el usuario.")
        chosen = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return string_list(chosen, "bundles")
    known = ", ".join(available)
    current_label = ",".join(current) or "base"
    while True:
        answer = input(
            f"Bundles disponibles: {known}\n"
            f"Bundles separados por comas; usa base/none para ninguno [{current_label}]: "
        ).strip()
        if not answer:
            return list(current)
        if answer.lower() in ("base", "none"):
            return []
        try:
            chosen = string_list([item.strip() for item in answer.split(",") if item.strip()], "bundles")
            unknown = sorted(set(chosen) - set(available))
            if unknown:
                print(f"Bundles desconocidos: {', '.join(unknown)}", file=sys.stderr)
                continue
            return chosen
        except ValueError as error:
            print(str(error), file=sys.stderr)


def staged_manifest_path() -> Path:
    return state_root() / "generated-manifest.json"


def staged_targets() -> dict[str, tuple[Path, Path]]:
    config = xdg_path("XDG_CONFIG_HOME", "~/.config")
    staged = state_root() / "staged"
    return {
        "qmd": (staged / "qmd" / "index.yml", config / "qmd" / "index.yml"),
        "restic": (staged / "restic" / "repository", config / "restic" / "repository"),
        "noctalia": (staged / "noctalia" / "zz-host-overrides.toml", config / "noctalia" / "zz-host-overrides.toml"),
    }


def install_staged_configs(plan: dict[str, Any]) -> None:
    """Install generated host configs atomically into XDG_CONFIG_HOME and clean deselected ones."""
    manifest_file = staged_manifest_path()
    previous: dict[str, str] = {}
    if manifest_file.is_file():
        try:
            loaded = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                previous = {str(k): str(v) for k, v in loaded.items()}
        except (OSError, json.JSONDecodeError):
            previous = {}
    selected = {
        "qmd": "productivity-extra" in plan.get("bundles", []),
        "restic": "backup" in plan.get("bundles", []),
        "noctalia": plan.get("noctalia_configured") is True,
    }
    current: dict[str, str] = {}
    for key, (source, target) in staged_targets().items():
        if selected.get(key) and source.is_file():
            if target.is_dir() and not target.is_symlink():
                raise ValueError(f"El destino generado es un directorio: {target}")
            contents = source.read_text(encoding="utf-8")
            write_private(target, contents, chmod_parent=False)
            current[key] = hashlib.sha256(contents.encode("utf-8")).hexdigest()
        elif key in previous and target.is_file() and not target.is_symlink():
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            if actual == previous[key]:
                target.unlink()
    write_private(manifest_file, json.dumps(current, indent=2, sort_keys=True) + "\n")


def detect_desktop_mode() -> str:
    """Return 'desktop' on Arch/CachyOS with CachyOS repos configured, else 'ai-only'."""
    if not shutil.which("pacman"):
        return "ai-only"
    pacman_conf = Path("/etc/pacman.conf")
    if pacman_conf.is_file():
        try:
            text = pacman_conf.read_text(encoding="utf-8", errors="ignore")
            if "[cachyos" in text:
                return "desktop"
        except OSError:
            pass
    return "ai-only"


def cmd_configure(args: argparse.Namespace) -> int:
    repo = repository(args.repo)
    path = host_path(args.host_config)
    existing = load_toml(path)
    if existing and existing.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("host.toml tiene un esquema no compatible")
    host: dict[str, Any] = without_retired_rgb(existing) if existing else {"schema": SCHEMA, "bundles": [], "hardware": {}, "input": {"keyboard_layouts": ["us"]}}
    if not isinstance(host, dict):
        raise ValueError("host.toml inválido")
    host["schema"] = SCHEMA
    host["bundles"] = string_list(args.bundle if args.bundle is not None else host.get("bundles"), "bundles")
    detected = detect()
    write_private(capabilities_path(), json.dumps(detected, indent=2, sort_keys=True) + "\n")
    if args.interactive and not sys.stdin.isatty():
        raise ValueError("--interactive requiere una terminal")
    interactive = sys.stdin.isatty()
    show_tui = interactive and tui_available()
    if show_tui:
        print(
            _TUI.render_section(
                "Configuración del equipo",
                "Preferencias privadas fuera de Git (host.toml)",
            ),
            file=sys.stderr,
        )
    if interactive:
        if show_tui:
            print(_TUI.render_step(1, 4, "Bundles opcionales"), file=sys.stderr)
        available_bundles = list(load_contract(repo).get("bundles", {}).keys())
        host["bundles"] = prompt_bundles(available_bundles, host["bundles"])

        if show_tui:
            print(_TUI.render_step(2, 4, "Teclado y entrada"), file=sys.stderr)
        input_config = host.setdefault("input", {})
        if not isinstance(input_config, dict):
            raise ValueError("input debe ser una tabla")
        current_layouts = input_config.get("keyboard_layouts", ["us"])
        while True:
            layout_answer = prompt_input("Layouts de teclado, en orden", ",".join(current_layouts))
            keyboard_layouts = [item.strip() for item in layout_answer.split(",") if item.strip()]
            if keyboard_layouts and all(re.fullmatch(r"[a-z]{2}", item) for item in keyboard_layouts):
                input_config["keyboard_layouts"] = keyboard_layouts
                break
            print("Layouts inválidos. Usa códigos de 2 letras separados por comas (ej. es,us).", file=sys.stderr)

        if show_tui:
            print(_TUI.render_step(3, 4, "Noctalia", "Ubicación, horario nocturno y grabador"), file=sys.stderr)
        noctalia_defaults = normalize_noctalia_preferences(host.get("noctalia", {}))
        location = noctalia_defaults["location"]
        recorder = noctalia_defaults["screen_recorder"]
        location["auto_locate"] = prompt_confirm("¿Localización automática de Noctalia?", default=location["auto_locate"])
        if location["auto_locate"]:
            location["latitude"], location["longitude"] = 0.0, 0.0
        else:
            for key, label, minimum, maximum in (("latitude", "Latitud", -90, 90), ("longitude", "Longitud", -180, 180)):
                while True:
                    answer = prompt_input(f"{label} local", str(location[key]))
                    try:
                        value = float(answer)
                        if minimum <= value <= maximum:
                            location[key] = value
                            break
                    except ValueError:
                        pass
                    print(f"{label} inválida (rango {minimum}..{maximum}).", file=sys.stderr)
        location["custom_schedule"] = prompt_confirm("¿Horario nocturno personalizado?", default=location["custom_schedule"])
        if location["custom_schedule"]:
            for key, label in (("sunrise", "Amanecer (HH:MM)"), ("sunset", "Anochecer (HH:MM)")):
                while True:
                    answer = prompt_input(label, str(location[key]))
                    if re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", answer):
                        location[key] = answer
                        break
                    print("Formato inválido. Usa HH:MM (ej. 07:30).", file=sys.stderr)
        while True:
            resolution_answer = prompt_input("Resolución de grabación", str(recorder["resolution"]))
            if re.fullmatch(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}", resolution_answer):
                recorder["resolution"] = resolution_answer
                break
            print("Formato inválido. Usa ANCHOxALTO (ej. 1920x1080).", file=sys.stderr)
        while True:
            frame_rate_answer = prompt_input("FPS de grabación", str(recorder["frame_rate"]))
            try:
                fps = int(frame_rate_answer)
                if 1 <= fps <= 240:
                    recorder["frame_rate"] = fps
                    break
            except ValueError:
                pass
            print("FPS inválidos (1..240).", file=sys.stderr)
        host["noctalia"] = {"location": location, "screen_recorder": recorder}
        normalize_noctalia_preferences(host["noctalia"])
    touchpad = any(item.get("class") == "touchpad" for item in detected.get("inputs", []) if isinstance(item, dict))
    input_config = host.setdefault("input", {})
    if not isinstance(input_config, dict):
        raise ValueError("input debe ser una tabla")
    input_config.setdefault("keyboard_layouts", ["us"])
    configured_layouts = input_config["keyboard_layouts"]
    if isinstance(configured_layouts, list) and len(configured_layouts) > 1:
        input_config.setdefault("toggle_layouts", True)
    if "local-ai" in host["bundles"]:
        input_config.setdefault("local_dictation", True)
    if "backup" in host["bundles"]:
        backup_config = host.setdefault("backup", {})
        if not isinstance(backup_config, dict):
            raise ValueError("backup debe ser una tabla")
        if not isinstance(backup_config.get("repository"), str) or not backup_config["repository"].strip():
            if not interactive:
                raise ValueError("El bundle backup requiere backup.repository")
            while True:
                repository_answer = prompt_input("Repositorio Restic de este equipo")
                if repository_answer.strip():
                    backup_config["repository"] = repository_answer.strip()
                    break
                print("El bundle backup requiere un repositorio Restic.", file=sys.stderr)
    if interactive and touchpad and "natural_scroll" not in input_config.get("touchpad", {}):
        input_config.setdefault("touchpad", {})["natural_scroll"] = prompt_confirm(
            "¿Activar scroll natural en el touchpad?", default=False
        )
    if touchpad:
        touchpad_config = input_config.setdefault("touchpad", {})
        if not isinstance(touchpad_config, dict):
            raise ValueError("input.touchpad debe ser una tabla")
        for key, value in (("tap_to_click", True), ("natural_scroll", False), ("disable_while_typing", True)):
            touchpad_config.setdefault(key, value)
        gestures = input_config.setdefault("gestures", {})
        if not isinstance(gestures, dict):
            raise ValueError("input.gestures debe ser una tabla")
        gestures.setdefault("workspace_swipe", True)
        gestures.setdefault("fingers", 4)
    hardware = host.setdefault("hardware", {})
    if not isinstance(hardware, dict):
        raise ValueError("hardware debe ser una tabla")
    displays = hardware.setdefault("displays", [])
    if not isinstance(displays, list):
        raise ValueError("hardware.displays debe ser una lista")
    known_displays = {item.get("name") for item in displays if isinstance(item, dict)}
    if show_tui:
        print(_TUI.render_step(4, 4, "Pantallas y hardware"), file=sys.stderr)
    if interactive and not detected.get("monitors"):
        print(
            "Aviso: Hyprland no ha devuelto pantallas. Se conservarán las reglas existentes "
            "y se usará el fallback automático si no hay ninguna.",
            file=sys.stderr,
        )
    for monitor in detected.get("monitors", []):
        if isinstance(monitor, dict) and SAFE_NAME.fullmatch(str(monitor.get("name", ""))) and monitor["name"] not in known_displays:
            position, scale, vrr = "auto", 1.0, False
            if interactive:
                while True:
                    position_answer = prompt_input(f"Posición de {monitor['name']}", "auto")
                    if position_answer == "auto" or re.fullmatch(r"-?[0-9]{1,5}x-?[0-9]{1,5}", position_answer):
                        position = position_answer
                        break
                    print("Posición inválida. Usa auto o XxY (ej. 0x0).", file=sys.stderr)
                while True:
                    scale_answer = prompt_input(f"Escala de {monitor['name']}", "1")
                    try:
                        parsed_scale = float(scale_answer)
                        if 0.5 <= parsed_scale <= 4:
                            scale = parsed_scale
                            break
                    except ValueError:
                        pass
                    print("Escala inválida (0.5..4).", file=sys.stderr)
                vrr = prompt_confirm(f"¿Activar VRR en {monitor['name']}?", default=False)
            displays.append({"name": monitor["name"], "mode": "preferred", "position": position, "scale": scale, "vrr": vrr})
    plan = resolve(repo, host, detected, safe_defaults=True)
    generated_hypr(plan)
    write_private(path, serialize_host(host))
    write_private(repo_registry_path(), str(repo) + "\n")
    if show_tui:
        noctalia = host.get("noctalia", {})
        loc = noctalia.get("location", {}) if isinstance(noctalia, dict) else {}
        rec = noctalia.get("screen_recorder", {}) if isinstance(noctalia, dict) else {}
        if loc.get("auto_locate"):
            loc_summary = "automática"
        elif "latitude" in loc and "longitude" in loc:
            loc_summary = f"{loc['latitude']}, {loc['longitude']}"
        else:
            loc_summary = "valores por defecto"
        if loc.get("custom_schedule"):
            loc_summary += f" ({loc.get('sunrise', '')}–{loc.get('sunset', '')})"
        rec_summary = (
            f"{rec.get('resolution', '?')} @ {rec.get('frame_rate', '?')} fps"
            if isinstance(rec, dict) and rec
            else "por defecto"
        )
        summary_rows = [
            ("Bundles", ", ".join(host["bundles"]) if host["bundles"] else "base"),
            ("Teclado", ",".join(input_config.get("keyboard_layouts", ["us"]))),
            ("Noctalia", loc_summary),
            ("Grabador", rec_summary),
            ("Pantallas", str(len(displays))),
            ("Archivo", str(path)),
        ]
        print(_TUI.render_summary_card("Configuración guardada", summary_rows), file=sys.stderr)
    print(path)
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    repo = repository(args.repo)
    configured_host = host_path(args.host_config)
    if not configured_host.is_file() and not args.safe_defaults:
        raise ValueError("Falta host.toml; ejecuta configure o usa --safe-defaults")
    host = load_toml(configured_host)
    caps = read_capabilities(Path(args.capabilities) if args.capabilities else None)
    plan = resolve(repo, host, caps, args.safe_defaults)
    if args.write:
        write_plan_and_hypr(plan)
        write_private(repo_registry_path(), str(repo) + "\n")
        if getattr(args, "install_staged", False):
            install_staged_configs(plan)
    print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    return cmd_resolve(args)


def cmd_refresh(args: argparse.Namespace) -> int:
    detected = detect()
    previous = read_capabilities()
    if previous and previous.get("fingerprint") != detected.get("fingerprint"):
        meaningful_keys = ("gpu_vendors", "monitors", "has_internal_panel", "backlights")
        meaningful_changes = {
            key: {"before": previous.get(key), "after": detected.get(key)}
            for key in meaningful_keys
            if previous.get(key) != detected.get(key)
        }
        if meaningful_changes:
            print(
                "Cambios de hardware detectados (host.toml no se modifica):\n"
                + json.dumps(meaningful_changes, indent=2, ensure_ascii=False),
                file=sys.stderr,
            )
            if not args.yes and sys.stdin.isatty():
                if not prompt_confirm("¿Actualizar el snapshot de hardware con estos cambios?", default=True):
                    return 1
    write_private(capabilities_path(), json.dumps(detected, indent=2, sort_keys=True) + "\n")
    args.capabilities = str(capabilities_path())
    return cmd_resolve(args)


def cmd_chezmoi_data(args: argparse.Namespace) -> int:
    repo = repository(args.repo)
    mode = args.mode or os.environ.get("DOTFILES_MODE") or detect_desktop_mode()
    if mode not in ("desktop", "ai-only"):
        raise ValueError(f"Modo inválido: {mode}")
    host_config_arg = args.host_config or os.environ.get("DOTFILES_HOST_CONFIG") or None
    caps_arg = args.capabilities or os.environ.get("DOTFILES_CAPABILITIES_JSON") or None
    safe_defaults = bool(args.safe_defaults or os.environ.get("DOTFILES_SAFE_DEFAULTS") == "1")
    configured_host = host_path(host_config_arg)
    if (
        mode == "desktop"
        and not configured_host.is_file()
        and not safe_defaults
        and sys.stdin.isatty()
    ):
        print("Primera instalación: se abrirá el asistente de configuración del equipo.", file=sys.stderr)
        configure_args = argparse.Namespace(
            repo=str(repo),
            host_config=host_config_arg,
            bundle=None,
            interactive=True,
        )
        cmd_configure(configure_args)
    caps_file = Path(caps_arg) if caps_arg else None
    caps = read_capabilities(caps_file)
    if mode == "desktop" and not caps and not caps_arg:
        caps = detect()
    host = load_toml(configured_host)
    if not host and mode == "desktop" and not safe_defaults:
        raise ValueError("Falta host.toml; ejecuta dotf host configure o usa --safe-defaults")
    plan = resolve(repo, host, caps, safe_defaults=True) if mode == "desktop" else {
        "bundles": [],
        "capabilities": [],
        "package_scopes": [],
    }
    ai_settings = host.get("ai", {})
    raw_clients = ai_settings.get("clients") if isinstance(ai_settings, dict) else None
    if isinstance(raw_clients, list) and raw_clients:
        if (any(not isinstance(item, str) or item not in {"claude", "antigravity", "codex"} for item in raw_clients)
                or len(set(raw_clients)) != len(raw_clients)):
            raise ValueError("ai.clients debe ser una lista no vacía sin duplicados de claude, antigravity, codex")
        ai_clients = ",".join(raw_clients)
    else:
        ai_clients = "claude,antigravity"
    payload = {
        "mode": mode,
        "bundles": plan["bundles"],
        "gpu_nvidia": "gpu-nvidia" in plan["capabilities"],
        "ai_clients": ai_clients,
        "package_scopes": plan["package_scopes"],
    }
    print(json.dumps(payload, sort_keys=True))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    host = load_toml(host_path(args.host_config))
    # Las elecciones son exportables; nunca incluimos datos detectados de hardware.
    if not SAFE_NAME.fullmatch(args.name):
        raise ValueError("Nombre de exportación inválido")
    lines = ["# Export saneado: sin pantallas, dispositivos ni audio", "schema = 1", "bundles = " + json.dumps(string_list(host.get("bundles"), "bundles"))]
    input_config = host.get("input", {})
    if not isinstance(input_config, dict):
        raise ValueError("input debe ser una tabla")
    layouts = input_config.get("keyboard_layouts", [])
    if layouts:
        if not isinstance(layouts, list) or not all(isinstance(item, str) and re.fullmatch(r"[a-z]{2}", item) for item in layouts):
            raise ValueError("input.keyboard_layouts inválido")
        lines.extend(["", "[input]", "keyboard_layouts = " + json.dumps(layouts)])
        for key in ("toggle_layouts", "local_dictation"):
            if key in input_config:
                if not isinstance(input_config[key], bool):
                    raise ValueError(f"input.{key} debe ser booleano")
                lines.append(f"{key} = {str(input_config[key]).lower()}")
    for section, allowed in (("touchpad", ("tap_to_click", "natural_scroll", "disable_while_typing")), ("gestures", ("workspace_swipe",))):
        values = input_config.get(section)
        if values is None:
            continue
        if not isinstance(values, dict):
            raise ValueError(f"input.{section} debe ser una tabla")
        exported = []
        for key in allowed:
            if key in values:
                if not isinstance(values[key], bool):
                    raise ValueError(f"input.{section}.{key} debe ser booleano")
                exported.append(f"{key} = {str(values[key]).lower()}")
        if section == "gestures" and values.get("workspace_swipe") is True:
            fingers = values.get("fingers", 4)
            if not isinstance(fingers, int) or isinstance(fingers, bool) or not 3 <= fingers <= 5:
                raise ValueError("input.gestures.fingers inválido")
            exported.append(f"fingers = {fingers}")
        if exported:
            lines.extend(["", f"[input.{section}]", *exported])
    contents = "\n".join(lines) + "\n"
    destination = state_root() / "exports" / (args.name + ".toml")
    write_private(destination, contents)
    print(destination)
    return 0

def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="dotf host")
    root.add_argument("--repo")
    commands = root.add_subparsers(dest="command", required=True)
    detect_parser = commands.add_parser("detect")
    detect_parser.add_argument("--write", action="store_true")
    detect_parser.set_defaults(handler=cmd_detect)
    configure = commands.add_parser("configure")
    configure.add_argument("--host-config")
    configure.add_argument("--bundle", action="append")
    configure.add_argument("--interactive", action="store_true")
    configure.set_defaults(handler=cmd_configure)
    for command in ("resolve", "show", "refresh"):
        item = commands.add_parser(command)
        item.add_argument("--host-config")
        item.add_argument("--capabilities")
        item.add_argument("--safe-defaults", action="store_true")
        item.add_argument("--write", action="store_true")
        item.add_argument("--install-staged", action="store_true")
        if command == "refresh":
            item.add_argument("--yes", action="store_true")
        item.set_defaults(handler={"resolve": cmd_resolve, "show": cmd_show, "refresh": cmd_refresh}[command])
    chezmoi_data = commands.add_parser("chezmoi-data")
    chezmoi_data.add_argument("--host-config")
    chezmoi_data.add_argument("--capabilities")
    chezmoi_data.add_argument("--mode", choices=("desktop", "ai-only"))
    chezmoi_data.add_argument("--safe-defaults", action="store_true")
    chezmoi_data.set_defaults(handler=cmd_chezmoi_data)
    export = commands.add_parser("export")
    export.add_argument("name")
    export.add_argument("--host-config")
    export.set_defaults(handler=cmd_export)
    return root


def main() -> int:
    try:
        args = parser().parse_args()
        return args.handler(args)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"dotf host: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
