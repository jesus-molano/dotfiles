#!/usr/bin/env python3
"""Auditoría híbrida e inspección/aceptación local de plugins de Noctalia.

Lee la política desde dotfiles.toml ([compatibility.noctalia_plugins]) y guarda
únicamente aceptaciones locales por equipo bajo $XDG_STATE_HOME/dotfiles/ para
no ensuciar el checkout Git de dotfiles.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any, Sequence

PLUGIN_LINE_RE = re.compile(
    r"^(?P<id>\S+)\s+\[(?P<source>[^\]]+)\]\s+(?P<version>\S+)\s+"
    r"(?P<state>enabled|disabled)(?:\s+(?P<extra>.+))?$"
)
VERSION_PARSE_RE = re.compile(
    r"^(?P<base>[0-9]+(?:\.[0-9]+)*)"
    r"(?:[-_]?(?P<pre_alpha>[A-Za-z][A-Za-z0-9._-]*)|[-_](?P<pre_num>[0-9][A-Za-z0-9._-]*))?"
    r"(?:\+[A-Za-z0-9._-]+)?$",
    re.ASCII,
)
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_DCS_RE = re.compile(r"\x1b[PX^_][^\x1b]*(?:\x1b\\)")
_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_ESC2_RE = re.compile(r"\x1b[@-Z\\-_]")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
STATE_SCHEMA = 1


def _sanitize_terminal_text(text: str) -> str:
    """Strip escape sequences (OSC/DCS/CSI/ESC) and C0/DEL/C1 control characters."""
    cleaned = _OSC_RE.sub("", text)
    cleaned = _DCS_RE.sub("", cleaned)
    cleaned = _CSI_RE.sub("", cleaned)
    cleaned = _ESC2_RE.sub("", cleaned)
    return _CTRL_RE.sub("", cleaned)


def _load_sibling(name: str) -> Any:
    path = Path(__file__).resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"No se pudo cargar {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


HOST = _load_sibling("dotfiles_host")
TUI = _load_sibling("dotf_tui")


def accepted_state_path() -> Path:
    return HOST.state_root() / "noctalia-plugins.json"


def load_accepted_state(path: Path | None = None) -> tuple[dict[str, dict[str, Any]], str | None]:
    target = path if path is not None else accepted_state_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, None
    except UnicodeDecodeError:
        return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
    except OSError as exc:
        return {}, f"No se pudo leer el estado local de plugins Noctalia ({target}): {exc}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
    if not isinstance(data, dict) or data.get("schema") != STATE_SCHEMA:
        return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
    accepted = data.get("accepted")
    if not isinstance(accepted, dict):
        return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
    validated: dict[str, dict[str, Any]] = {}
    for plugin_id, entry in accepted.items():
        if not isinstance(plugin_id, str) or not HOST.SAFE_PLUGIN_ID.fullmatch(plugin_id):
            return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
        if not isinstance(entry, dict):
            return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
        version = entry.get("version")
        source = entry.get("source")
        accepted_at = entry.get("accepted_at")
        if not isinstance(version, str) or not HOST.SAFE_VERSION.fullmatch(version):
            return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
        if source not in ("official", "community"):
            return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
        if accepted_at is not None and (isinstance(accepted_at, bool) or not isinstance(accepted_at, int)):
            return {}, f"Estado local de plugins Noctalia corrupto ({target}); se ignora hasta aceptar de nuevo"
        item: dict[str, Any] = {"version": version, "source": source}
        if accepted_at is not None:
            item["accepted_at"] = accepted_at
        validated[plugin_id] = item
    return validated, None


def save_accepted_version(
    plugin_id: str,
    version: str,
    source: str,
    *,
    path: Path | None = None,
) -> Path:
    if not HOST.SAFE_PLUGIN_ID.fullmatch(plugin_id):
        raise ValueError(f"ID de plugin inválido: {plugin_id}")
    if not HOST.SAFE_VERSION.fullmatch(version):
        raise ValueError(f"Versión inválida: {version}")
    if source not in ("official", "community"):
        raise ValueError(f"Origen inválido para aceptación local: {source}")
    target = path if path is not None else accepted_state_path()
    accepted, warning = load_accepted_state(target)
    if warning is not None:
        accepted = {}
    accepted[plugin_id] = {
        "version": version,
        "source": source,
        "accepted_at": int(time.time()),
    }
    payload = json.dumps({"schema": STATE_SCHEMA, "accepted": dict(sorted(accepted.items()))}, indent=2) + "\n"
    HOST.write_private(target, payload)
    return target


def _split_version(version: str) -> tuple[list[str], list[str]]:
    match = VERSION_PARSE_RE.match(version.strip())
    if not match:
        raise ValueError(f"Versión no válida: {version}")
    base = match.group("base").split(".")
    raw_pre = match.group("pre_alpha") or match.group("pre_num") or ""
    pre = re.findall(r"[0-9]+|[A-Za-z]+", raw_pre) if raw_pre else []
    return base, pre


def _cmp_scalar(left: str, right: str) -> int:
    left_num = left.isascii() and left.isdigit()
    right_num = right.isascii() and right.isdigit()
    if left_num and right_num:
        li, ri = int(left), int(right)
        return -1 if li < ri else 1 if li > ri else 0
    if left_num:
        return -1
    if right_num:
        return 1
    return -1 if left < right else 1 if left > right else 0


def compare_versions(a: str, b: str) -> int:
    """Compare numeric plugin versions (-1 if a < b, 0 if equal, 1 if a > b).

    Build metadata (+...) is ignored per SemVer. Raises ValueError for non-numeric
    or malformed versions such as 'v0.1.0'.
    """
    base_a, pre_a = _split_version(a)
    base_b, pre_b = _split_version(b)
    max_len = max(len(base_a), len(base_b))
    for idx in range(max_len):
        sa = base_a[idx] if idx < len(base_a) else "0"
        sb = base_b[idx] if idx < len(base_b) else "0"
        cmp = _cmp_scalar(sa, sb)
        if cmp != 0:
            return cmp
    if not pre_a and not pre_b:
        return 0
    if not pre_a:
        return 1
    if not pre_b:
        return -1
    for sa, sb in zip(pre_a, pre_b):
        cmp = _cmp_scalar(sa, sb)
        if cmp != 0:
            return cmp
    if len(pre_a) == len(pre_b):
        return 0
    return -1 if len(pre_a) < len(pre_b) else 1


def _safe_compare_versions(a: str, b: str) -> int | None:
    try:
        return compare_versions(a, b)
    except ValueError:
        return None


def _latest_version(first: str | None, second: str | None) -> str | None:
    if first and second:
        cmp = _safe_compare_versions(first, second)
        if cmp is None:
            return first
        return first if cmp >= 0 else second
    return first or second


def resolve_wayland_display() -> str | None:
    current = os.environ.get("WAYLAND_DISPLAY", "")
    if current:
        return current
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return None
    try:
        completed = subprocess.run(
            [systemctl, "--user", "show-environment"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=2.0,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if completed.returncode != 0:
        return None
    for line in completed.stdout.splitlines():
        if line.startswith("WAYLAND_DISPLAY="):
            value = line.split("=", 1)[1].strip()
            return value or None
    return None


def run_noctalia_plugins_cmd(*args: str) -> tuple[int, str, str]:
    noctalia = shutil.which("noctalia")
    if not noctalia:
        return 127, "", "noctalia no está disponible"
    env = dict(os.environ)
    if not env.get("WAYLAND_DISPLAY"):
        wl_disp = resolve_wayland_display()
        if wl_disp:
            env["WAYLAND_DISPLAY"] = wl_disp
    try:
        completed = subprocess.run(
            [noctalia, "msg", "plugins", *args],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=5.0,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return 124, "", "tiempo de espera agotado al consultar Noctalia"
    except OSError as exc:
        return 127, "", str(exc)
    return completed.returncode, completed.stdout, completed.stderr


def parse_plugin_list(raw: str) -> dict[str, dict[str, Any]]:
    parsed: dict[str, dict[str, Any]] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = PLUGIN_LINE_RE.match(stripped)
        if not match:
            continue
        data = match.groupdict()
        raw_id = data["id"]
        clean_id = _sanitize_terminal_text(raw_id)
        if not clean_id or clean_id != raw_id:
            continue
        raw_source = data["source"]
        clean_source = _sanitize_terminal_text(raw_source)
        raw_version = data["version"]
        clean_version = _sanitize_terminal_text(raw_version)
        clean_extra = _sanitize_terminal_text((data.get("extra") or "").strip())
        parsed[clean_id] = {
            "id": clean_id,
            "source": clean_source,
            "version": clean_version,
            "state": data["state"],
            "extra": clean_extra,
            "source_tainted": clean_source != raw_source,
            "version_tainted": clean_version != raw_version,
        }
    return parsed


def load_plugin_requirements(repo: Path) -> dict[str, dict[str, Any]]:
    contract = HOST.load_contract(repo)
    return HOST.noctalia_plugin_requirements(contract)


def audit_plugins(
    requirements: dict[str, dict[str, Any]],
    *,
    live_plugins: dict[str, dict[str, Any]],
    accepted_state: dict[str, dict[str, Any]] | None = None,
    state_warning: str | None = None,
    data_home: Path | None = None,
) -> list[dict[str, Any]]:
    """Evaluate installed Noctalia plugins against the hybrid contract without I/O side effects."""
    accepted = accepted_state or {}
    resolved_data = data_home if data_home is not None else HOST.xdg_path("XDG_DATA_HOME", "~/.local/share")
    findings: list[dict[str, Any]] = []

    if state_warning is not None:
        findings.append(
            {
                "id": "_state",
                "label": "Estado local de plugins",
                "source": "",
                "policy": "",
                "expected": "",
                "minimum": None,
                "reviewed": None,
                "accepted": None,
                "live_version": None,
                "live_source": None,
                "live_state": None,
                "status": "corrupt_state",
                "severity": "warn",
                "message": state_warning,
                "actionable": False,
                "action_kind": None,
            }
        )

    for plugin_id, spec in requirements.items():
        label = spec["label"]
        source = spec["source"]
        policy = spec["policy"]
        minimum = spec.get("minimum")
        reviewed = spec.get("reviewed")
        pinned_version = spec.get("version")
        accepted_entry = accepted.get(plugin_id)
        accepted_version = (
            accepted_entry.get("version")
            if isinstance(accepted_entry, dict) and accepted_entry.get("source") == source
            else None
        )
        live = live_plugins.get(plugin_id)
        live_version = live["version"] if live else None
        live_source = live["source"] if live else None
        live_state = live["state"] if live else None

        expected = ""
        if policy == "minimum":
            expected = f">= {minimum}"
        elif policy == "review":
            expected = accepted_version or reviewed or ""
        elif policy == "local":
            expected = pinned_version or ""

        base: dict[str, Any] = {
            "id": plugin_id,
            "label": label,
            "source": source,
            "policy": policy,
            "expected": expected,
            "minimum": minimum,
            "reviewed": reviewed,
            "accepted": accepted_version,
            "live_version": live_version,
            "live_source": live_source,
            "live_state": live_state,
            "source_tainted": bool(live and live.get("source_tainted")),
            "version_tainted": bool(live and live.get("version_tainted")),
            "actionable": False,
            "action_kind": None,
        }

        if live is not None and (live.get("version_tainted") or live.get("source_tainted")):
            base.update(
                status="invalid_version",
                severity="fail",
                message=f"{label} devolvió metadatos con caracteres de control no válidos: [{live_source}] {live_version}",
            )
            findings.append(base)
            continue

        if policy == "minimum":
            if live is None:
                base.update(
                    status="missing",
                    severity="fail",
                    message=f"{label} no encontrado en el catálogo de Noctalia",
                )
            elif live_source != source:
                base.update(
                    status="source_mismatch",
                    severity="fail",
                    message=f"{label} esperado [{source}], activo [{live_source}] {live_version}",
                )
            else:
                cmp = _safe_compare_versions(live_version or "", str(minimum))
                if cmp is None:
                    base.update(
                        status="invalid_version",
                        severity="fail",
                        message=f"{label} tiene una versión no válida: {_sanitize_terminal_text(str(live_version))} (mínimo {minimum})",
                    )
                elif live_state != "enabled":
                    if cmp < 0:
                        base.update(
                            status="below_minimum_disabled",
                            severity="fail",
                            message=f"{label} {live_version} está deshabilitado y es anterior al mínimo {minimum}",
                        )
                    else:
                        base.update(
                            status="disabled",
                            severity="fail",
                            message=f"{label} deshabilitado (actual: {live_version}; activa con: dotf plugins)",
                            actionable=True,
                            action_kind="enable",
                        )
                elif cmp < 0:
                    base.update(
                        status="below_minimum",
                        severity="fail",
                        message=f"{label} {live_version} es anterior al mínimo {minimum}",
                    )
                else:
                    base.update(
                        status="ok",
                        severity="ok",
                        message=f"{label} {live_version} habilitado (>= {minimum})",
                    )
        elif policy == "review":
            if live is None:
                base.update(
                    status="missing",
                    severity="fail",
                    message=f"{label} no encontrado en el catálogo de Noctalia",
                )
            elif live_source != source:
                base.update(
                    status="source_mismatch",
                    severity="fail",
                    message=f"{label} esperado [{source}], activo [{live_source}] {live_version}",
                )
            else:
                cmp = _safe_compare_versions(live_version or "", str(minimum))
                is_reviewed = live_version == reviewed
                is_accepted = accepted_version is not None and live_version == accepted_version
                if cmp is None:
                    base.update(
                        status="invalid_version",
                        severity="fail",
                        message=f"{label} tiene una versión no válida: {_sanitize_terminal_text(str(live_version))} (mínimo {minimum})",
                    )
                elif live_state != "enabled":
                    if cmp < 0:
                        base.update(
                            status="below_minimum_disabled",
                            severity="fail",
                            message=f"{label} {live_version} está deshabilitado y es anterior al mínimo {minimum}",
                        )
                    elif not is_reviewed and not is_accepted:
                        prev_ref = _latest_version(reviewed, accepted_version)
                        base.update(
                            status="disabled_needs_review",
                            severity="fail",
                            message=(
                                f"{label} deshabilitado con versión sin revisar: {prev_ref} -> {live_version} "
                                "(revisa con: dotf plugins)"
                            ),
                            actionable=True,
                            action_kind="enable_and_review",
                        )
                    else:
                        base.update(
                            status="disabled",
                            severity="fail",
                            message=f"{label} deshabilitado (actual: {live_version}; activa con: dotf plugins)",
                            actionable=True,
                            action_kind="enable",
                        )
                elif cmp < 0:
                    base.update(
                        status="below_minimum",
                        severity="fail",
                        message=f"{label} {live_version} es anterior al mínimo {minimum}",
                    )
                elif is_reviewed:
                    base.update(
                        status="ok",
                        severity="ok",
                        message=f"{label} {live_version} habilitado",
                    )
                elif is_accepted:
                    base.update(
                        status="ok",
                        severity="ok",
                        message=f"{label} {live_version} habilitado (aceptado localmente; base repo {reviewed})",
                    )
                else:
                    prev_ref = _latest_version(reviewed, accepted_version)
                    base.update(
                        status="needs_review",
                        severity="warn",
                        message=(
                            f"{label} cambió de versión: {prev_ref} -> {live_version} "
                            "(habilitado; revisa y acepta con: dotf plugins)"
                        ),
                        actionable=True,
                        action_kind="review",
                    )
        else:
            local_dir = spec["local_dir"]
            manifest = resolved_data / "noctalia" / "plugins" / local_dir / "plugin.toml"
            if not manifest.is_file():
                if spec.get("optional_deploy") is True:
                    base.update(
                        status="pending_deploy",
                        severity="info",
                        message=f"{label} {pinned_version} pendiente de despliegue (just apply desde main)",
                    )
                else:
                    base.update(
                        status="not_deployed",
                        severity="fail",
                        message=f"{label} {pinned_version} no está desplegado (ejecuta dotf apply desde main)",
                    )
            elif live is None:
                base.update(
                    status="missing",
                    severity="fail",
                    message=f"{label} {pinned_version} desplegado pero no detectado por Noctalia",
                )
            elif live_source != "local" or live_version != pinned_version:
                base.update(
                    status="version_mismatch",
                    severity="fail",
                    message=f"{label} esperado [local] {pinned_version}, activo [{live_source}] {live_version}",
                )
            elif live_state != "enabled":
                base.update(
                    status="disabled",
                    severity="fail",
                    message=f"{label} {pinned_version} desplegado pero deshabilitado (activa con: dotf plugins)",
                    actionable=True,
                    action_kind="enable",
                )
            else:
                base.update(
                    status="ok",
                    severity="ok",
                    message=f"{label} {pinned_version} habilitado",
                )

        findings.append(base)
    return findings


def inspect_plugin_changes(
    plugin_id: str,
    spec: dict[str, Any],
    *,
    state_home: Path | None = None,
    data_home: Path | None = None,
) -> dict[str, Any]:
    """Read local materialized manifest metadata and offline commit subjects without network access."""
    resolved_state = state_home if state_home is not None else HOST.xdg_path("XDG_STATE_HOME", "~/.local/state")
    resolved_data = data_home if data_home is not None else HOST.xdg_path("XDG_DATA_HOME", "~/.local/share")
    source = spec["source"]
    repo_subdir = spec.get("repo_subdir")
    manifest_path: Path | None = None
    if source == "local":
        manifest_path = resolved_data / "noctalia" / "plugins" / spec["local_dir"] / "plugin.toml"
    elif repo_subdir:
        manifest_path = resolved_state / "noctalia" / "plugins" / "materialized" / source / repo_subdir / "plugin.toml"

    info: dict[str, Any] = {
        "id": plugin_id,
        "manifest_path": str(manifest_path) if manifest_path else None,
        "version": None,
        "plugin_api": None,
        "dependencies": [],
        "widgets": [],
        "panels": [],
        "commits": [],
    }

    if manifest_path is not None and manifest_path.is_file():
        try:
            manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            manifest = {}
        if isinstance(manifest, dict):
            if isinstance(manifest.get("version"), str):
                info["version"] = _sanitize_terminal_text(manifest["version"])
            if isinstance(manifest.get("plugin_api"), int):
                info["plugin_api"] = manifest["plugin_api"]
            deps = manifest.get("dependencies")
            if isinstance(deps, list):
                sanitized_deps = []
                for dep in deps:
                    if isinstance(dep, str) and dep:
                        clean_dep = _sanitize_terminal_text(dep)
                        if clean_dep:
                            sanitized_deps.append(
                                {"name": clean_dep, "present": dep == clean_dep and shutil.which(clean_dep) is not None}
                            )
                info["dependencies"] = sanitized_deps
            widgets = manifest.get("widget")
            if isinstance(widgets, list):
                info["widgets"] = [
                    _sanitize_terminal_text(str(item["id"]))
                    for item in widgets
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                ]
            panels = manifest.get("panel")
            if isinstance(panels, list):
                info["panels"] = [
                    _sanitize_terminal_text(str(item["id"]))
                    for item in panels
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                ]

    if source in ("official", "community") and repo_subdir:
        repo_dir = resolved_state / "noctalia" / "plugins" / "sources" / source / "repo"
        if (repo_dir / ".git").exists():
            # Sources are partial clones (blob:none); block lazy fetches and never run -p, -S, show, or diff.
            env = dict(os.environ)
            env["GIT_TERMINAL_PROMPT"] = "0"
            env["GIT_NO_LAZY_FETCH"] = "1"
            try:
                completed = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(repo_dir),
                        "log",
                        "-n",
                        "8",
                        "--date=short",
                        "--format=%h %ad %s",
                        "--",
                        repo_subdir,
                    ],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=2.0,
                    env=env,
                )
                if completed.returncode == 0:
                    info["commits"] = [
                        clean
                        for line in completed.stdout.splitlines()
                        if (clean := _sanitize_terminal_text(line).strip())
                    ]
            except (subprocess.TimeoutExpired, OSError):
                pass

    return info


def _fetch_live_plugins() -> tuple[dict[str, dict[str, Any]] | None, str]:
    rc, stdout, stderr = run_noctalia_plugins_cmd("list")
    if rc != 0:
        detail = (stderr or stdout or "error al consultar noctalia msg plugins list").strip().splitlines()
        return None, detail[0] if detail else "error al consultar Noctalia"
    return parse_plugin_list(stdout), ""


def _render_status_table(findings: Sequence[dict[str, Any]]) -> str:
    headers = ("Plugin", "Origen", "Política", "Esperada", "Instalada", "Estado")
    rows: list[tuple[str, str, str, str, str, str]] = []
    warnings: list[str] = []
    for item in findings:
        if item["id"] == "_state":
            warnings.append(str(item["message"]))
            continue
        severity = item["severity"]
        state_text = str(item["live_state"] or "ausente")
        if severity == "ok":
            status_cell = f"✓ {state_text}"
        elif severity == "warn":
            status_cell = f"! revisar ({state_text})"
        elif severity == "info":
            status_cell = "· pendiente"
        else:
            status_cell = f"✗ {item['status']}"
        expected = str(item["expected"] or "-")
        if item["policy"] == "review" and item["accepted"]:
            expected = f"{item['accepted']} (local)"
        installed = str(item["live_version"] or "-")
        rows.append(
            (
                str(item["id"]),
                str(item["source"]),
                str(item["policy"]),
                expected,
                installed,
                status_cell,
            )
        )

    widths = [
        max(TUI.display_width(headers[col]), *(TUI.display_width(row[col]) for row in rows))
        if rows
        else TUI.display_width(headers[col])
        for col in range(len(headers))
    ]
    use_color = TUI.color_enabled() and sys.stdout.isatty()
    lines: list[str] = []
    for warn_msg in warnings:
        prefix = "\033[1;33m!\033[0m" if use_color else "!"
        lines.append(f"{prefix} {warn_msg}")
    if rows:
        header_line = "  ".join(headers[i].ljust(widths[i]) for i in range(len(headers)))
        sep_line = "  ".join("-" * widths[i] for i in range(len(headers)))
        lines.append(header_line)
        lines.append(sep_line)
        for row in rows:
            padded = []
            for idx, cell in enumerate(row):
                pad = " " * max(0, widths[idx] - TUI.display_width(cell))
                rendered = cell + pad
                if idx == 5 and use_color:
                    if cell.startswith("✓"):
                        rendered = f"\033[32m{rendered}\033[0m"
                    elif cell.startswith("!"):
                        rendered = f"\033[1;33m{rendered}\033[0m"
                    elif cell.startswith("✗"):
                        rendered = f"\033[1;31m{rendered}\033[0m"
                    elif cell.startswith("·"):
                        rendered = f"\033[90m{rendered}\033[0m"
                padded.append(rendered)
            lines.append("  ".join(padded))
    return "\n".join(lines)


def _print_plugin_inspection(item: dict[str, Any], details: dict[str, Any]) -> None:
    label = _sanitize_terminal_text(str(item["label"]))
    plugin_id = _sanitize_terminal_text(str(item["id"]))
    source = _sanitize_terminal_text(str(item["source"]))
    policy = _sanitize_terminal_text(str(item["policy"]))
    live_version = _sanitize_terminal_text(str(item["live_version"] or "ausente"))
    live_state = _sanitize_terminal_text(str(item["live_state"] or "ausente"))
    if item["status"] in ("needs_review", "disabled_needs_review"):
        prev_ref = _sanitize_terminal_text(str(_latest_version(item.get("reviewed"), item.get("accepted")) or "-"))
        change_text = f"{prev_ref} -> {live_version} (pendiente de revisión)"
    elif policy == "review":
        change_text = f"{live_version} (base repo {_sanitize_terminal_text(str(item['reviewed']))})"
    elif policy == "minimum":
        change_text = f"{live_version} (>= {_sanitize_terminal_text(str(item['minimum']))})"
    else:
        change_text = f"{live_version} (esperada {_sanitize_terminal_text(str(item['expected']))})"

    deps = details.get("dependencies") or []
    if deps:
        deps_text = ", ".join(
            f"{'✓' if d['present'] else '✗'} {_sanitize_terminal_text(str(d['name']))}" for d in deps
        )
    else:
        deps_text = "ninguna"

    live_source = _sanitize_terminal_text(str(item.get("live_source") or ""))
    source_label = (
        f"{live_source} (esperado {source}; {policy})"
        if live_source and live_source != source
        else f"{source} ({policy})"
    )
    rows = [
        ("ID", plugin_id),
        ("Origen", source_label),
        ("Versión", change_text),
        ("Estado", live_state),
        ("plugin_api", str(details["plugin_api"]) if details.get("plugin_api") is not None else "n/d"),
        ("Dependencias", deps_text),
        ("Widgets", ", ".join(_sanitize_terminal_text(str(w)) for w in details["widgets"]) if details.get("widgets") else "ninguno"),
        ("Paneles", ", ".join(_sanitize_terminal_text(str(p)) for p in details["panels"]) if details.get("panels") else "ninguno"),
    ]
    print(TUI.render_section(label, plugin_id))
    print(TUI.render_summary_card("Detalles del plugin", rows))
    commits = details.get("commits") or []
    if commits:
        print("\nÚltimos commits locales (sin red):")
        for commit in commits:
            print(f"  {_sanitize_terminal_text(str(commit))}")
    elif source in ("official", "community"):
        print("\nCommits locales no disponibles en el caché de fuentes.")
    print()


def _save_acceptance_cli(plugin_id: str, version: str, source: str) -> bool:
    try:
        saved_path = save_accepted_version(plugin_id, version, source)
    except (OSError, ValueError) as exc:
        print(f"✗ No se pudo guardar la aceptación local: {exc}", file=sys.stderr)
        return False
    print(f"✓ Versión {version} de {plugin_id} aceptada en {saved_path}")
    return True


def _handle_actionable_item(
    item: dict[str, Any],
    spec: dict[str, Any],
) -> bool:
    details = inspect_plugin_changes(item["id"], spec)
    _print_plugin_inspection(item, details)
    safe_ver = _sanitize_terminal_text(str(item["live_version"] or ""))

    if item["action_kind"] == "review":
        choice = TUI.choose(
            [
                TUI.MenuItem("a", "accept", f"Aceptar versión {safe_ver}", "guardar en estado local XDG"),
                TUI.MenuItem("d", "disable", "Deshabilitar plugin", "noctalia msg plugins disable", tone="danger"),
                TUI.MenuItem("o", "skip", "Omitir por ahora", "mantener el aviso en doctor", tone="muted"),
            ],
            header=f"¿Qué quieres hacer con {item['label']}?",
        )
        if choice == "accept":
            return _save_acceptance_cli(item["id"], str(item["live_version"]), str(item["source"]))
        if choice == "disable":
            rc, stdout, stderr = run_noctalia_plugins_cmd("disable", item["id"])
            if rc == 0:
                print(f"✓ Plugin {item['id']} deshabilitado.")
                return True
            msg = (stderr or stdout or "fallo al deshabilitar").strip()
            print(f"✗ No se pudo deshabilitar {item['id']}: {msg}", file=sys.stderr)
            return False
        return False

    if item["action_kind"] == "enable_and_review":
        choice = TUI.choose(
            [
                TUI.MenuItem("a", "accept_and_enable", f"Aceptar y habilitar versión {safe_ver}", "habilita y guarda en estado local XDG"),
                TUI.MenuItem("o", "skip", "Omitir por ahora", "mantener deshabilitado en doctor", tone="muted"),
            ],
            header=f"{item['label']} tiene una versión sin revisar; ¿qué deseas hacer?",
        )
        if choice == "accept_and_enable":
            rc, stdout, stderr = run_noctalia_plugins_cmd("enable", item["id"])
            if rc != 0:
                msg = (stderr or stdout or "fallo al habilitar").strip()
                print(f"✗ No se pudo habilitar {item['id']}: {msg}", file=sys.stderr)
                return False
            print(f"✓ Plugin {item['id']} habilitado.")
            _save_acceptance_cli(item["id"], str(item["live_version"]), str(item["source"]))
            return True
        return False

    if item["action_kind"] == "enable":
        choice = TUI.choose(
            [
                TUI.MenuItem("h", "enable", "Habilitar plugin", "noctalia msg plugins enable"),
                TUI.MenuItem("o", "skip", "Omitir por ahora", "mantener el fallo en doctor", tone="muted"),
            ],
            header=f"¿Quieres habilitar {item['label']}?",
        )
        if choice == "enable":
            rc, stdout, stderr = run_noctalia_plugins_cmd("enable", item["id"])
            if rc == 0:
                print(f"✓ Plugin {item['id']} habilitado.")
                return True
            msg = (stderr or stdout or "fallo al habilitar").strip()
            print(f"✗ No se pudo habilitar {item['id']}: {msg}", file=sys.stderr)
            return False
        return False

    return False


def _manage_single_plugin(item: dict[str, Any], spec: dict[str, Any]) -> bool:
    details = inspect_plugin_changes(item["id"], spec)
    _print_plugin_inspection(item, details)
    menu: list[Any] = []
    safe_ver = _sanitize_terminal_text(str(item["live_version"] or ""))
    source_ok = item["live_source"] == spec["source"] and not item.get("source_tainted")
    min_ok = True
    if spec.get("minimum") is not None:
        cmp = _safe_compare_versions(str(item["live_version"] or ""), str(spec["minimum"]))
        min_ok = cmp is not None and cmp >= 0
    if item["policy"] == "local":
        version_ok = not item.get("version_tainted") and item["live_version"] == spec.get("version")
    else:
        version_ok = not item.get("version_tainted") and min_ok
    needs_review_ack = (
        item["policy"] == "review"
        and source_ok
        and item["live_version"]
        and version_ok
        and item["live_version"] != spec.get("reviewed")
        and item["live_version"] != item.get("accepted")
    )

    if item["live_state"] == "enabled" and needs_review_ack:
        menu.append(
            TUI.MenuItem("a", "accept", f"Aceptar versión {safe_ver}", "guardar en estado local XDG")
        )
    if item["live_state"] == "disabled":
        if source_ok and version_ok:
            if needs_review_ack:
                menu.append(
                    TUI.MenuItem(
                        "a",
                        "accept_and_enable",
                        f"Aceptar y habilitar versión {safe_ver}",
                        "habilita y guarda en estado local XDG",
                    )
                )
            else:
                menu.append(TUI.MenuItem("h", "enable", "Habilitar plugin", "noctalia msg plugins enable"))
    elif item["live_state"] == "enabled":
        menu.append(
            TUI.MenuItem("d", "disable", "Deshabilitar plugin", "noctalia msg plugins disable", tone="danger")
        )
    menu.append(TUI.MenuItem("v", "back", "Volver", "regresar sin cambios", tone="muted"))

    choice = TUI.choose(menu, header=f"Acciones para {item['label']}", allow_back_keys=True)
    if choice == "accept":
        return _save_acceptance_cli(item["id"], str(item["live_version"]), str(item["source"]))
    if choice == "accept_and_enable":
        rc, stdout, stderr = run_noctalia_plugins_cmd("enable", item["id"])
        if rc != 0:
            print(f"✗ No se pudo habilitar {item['id']}: {(stderr or stdout).strip()}", file=sys.stderr)
            return False
        print(f"✓ Plugin {item['id']} habilitado.")
        _save_acceptance_cli(item["id"], str(item["live_version"]), str(item["source"]))
        return True
    if choice == "enable":
        rc, stdout, stderr = run_noctalia_plugins_cmd("enable", item["id"])
        if rc == 0:
            print(f"✓ Plugin {item['id']} habilitado.")
            return True
        print(f"✗ No se pudo habilitar {item['id']}: {(stderr or stdout).strip()}", file=sys.stderr)
        return False
    if choice == "disable":
        rc, stdout, stderr = run_noctalia_plugins_cmd("disable", item["id"])
        if rc == 0:
            print(f"✓ Plugin {item['id']} deshabilitado.")
            return True
        print(f"✗ No se pudo deshabilitar {item['id']}: {(stderr or stdout).strip()}", file=sys.stderr)
        return False
    return False


def cmd_audit(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    requirements = load_plugin_requirements(repo)
    live, err = _fetch_live_plugins()
    if live is None:
        print(err, file=sys.stderr)
        return 1
    accepted, warning = load_accepted_state()
    findings = audit_plugins(requirements, live_plugins=live, accepted_state=accepted, state_warning=warning)
    if args.format == "json":
        print(json.dumps(findings, indent=2, ensure_ascii=False))
        return 0
    for item in findings:
        print(f"{item['severity']}\t{item['message']}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    requirements = load_plugin_requirements(repo)
    live, err = _fetch_live_plugins()
    if live is None:
        print(f"! No se pudo consultar plugins Noctalia activos: {err}", file=sys.stderr)
        return 1
    accepted, warning = load_accepted_state()
    findings = audit_plugins(requirements, live_plugins=live, accepted_state=accepted, state_warning=warning)
    print(_render_status_table(findings))
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    requirements = load_plugin_requirements(repo)
    plugin_id = args.plugin_id
    spec = requirements.get(plugin_id)
    if spec is None:
        print(f"✗ Plugin no declarado en dotfiles.toml: {plugin_id}", file=sys.stderr)
        return 1
    if spec["policy"] != "review":
        print(
            f"✗ Solo se pueden aceptar localmente plugins con política 'review' ({plugin_id} es '{spec['policy']}').",
            file=sys.stderr,
        )
        return 1
    live, err = _fetch_live_plugins()
    if live is None:
        print(f"✗ No se pudo consultar Noctalia: {err}", file=sys.stderr)
        return 1
    entry = live.get(plugin_id)
    if entry is None:
        print(f"✗ {plugin_id} no está presente en el catálogo activo de Noctalia.", file=sys.stderr)
        return 1
    if entry.get("version_tainted") or entry.get("source_tainted"):
        print(
            f"✗ {plugin_id} devolvió metadatos con caracteres de control no válidos; no se puede aceptar.",
            file=sys.stderr,
        )
        return 1
    if entry["source"] != spec["source"]:
        print(
            f"✗ Origen incompatible para {plugin_id}: esperado [{spec['source']}], activo [{entry['source']}].",
            file=sys.stderr,
        )
        return 1
    if entry["state"] != "enabled":
        print(f"✗ {plugin_id} está deshabilitado; habilítalo antes de aceptar su versión.", file=sys.stderr)
        return 1
    try:
        cmp = compare_versions(entry["version"], str(spec["minimum"]))
    except ValueError:
        print(
            f"✗ {plugin_id} tiene una versión no válida: {_sanitize_terminal_text(entry['version'])}; no se puede aceptar.",
            file=sys.stderr,
        )
        return 1
    if cmp < 0:
        print(
            f"✗ {plugin_id} {entry['version']} es anterior al mínimo {spec['minimum']}; no se puede aceptar.",
            file=sys.stderr,
        )
        return 1
    return 0 if _save_acceptance_cli(plugin_id, entry["version"], entry["source"]) else 1


def cmd_toggle(args: argparse.Namespace, action: str) -> int:
    plugin_id = args.plugin_id
    if not HOST.SAFE_PLUGIN_ID.fullmatch(plugin_id):
        print(f"✗ ID de plugin inválido: {plugin_id}", file=sys.stderr)
        return 2
    rc, stdout, stderr = run_noctalia_plugins_cmd(action, plugin_id)
    if stdout.strip():
        print(stdout.strip())
    if stderr.strip():
        print(stderr.strip(), file=sys.stderr)
    return rc


def cmd_review(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    requirements = load_plugin_requirements(repo)
    live, err = _fetch_live_plugins()
    if live is None:
        print(f"! No se pudo consultar plugins Noctalia activos: {err}", file=sys.stderr)
        return 1
    accepted, warning = load_accepted_state()
    findings = audit_plugins(requirements, live_plugins=live, accepted_state=accepted, state_warning=warning)
    actionable = [item for item in findings if item.get("actionable")]
    interactive = sys.stdin.isatty() and sys.stdout.isatty()

    if not interactive:
        if warning:
            print(f"! {warning}")
        if actionable:
            for item in actionable:
                prefix = "!" if item["severity"] == "warn" else "✗"
                print(f"{prefix} {item['message']}")
        else:
            print("✓ Sin cambios ni incidencias pendientes en plugins Noctalia.")
        return 0

    changed = False
    if actionable:
        for item in actionable:
            if _handle_actionable_item(item, requirements[item["id"]]):
                changed = True
    elif not args.all:
        print("✓ Sin cambios ni incidencias pendientes en plugins Noctalia.")

    if args.all:
        while True:
            live, err = _fetch_live_plugins()
            if live is None:
                print(f"! No se pudo consultar plugins Noctalia activos: {err}", file=sys.stderr)
                break
            accepted, warning = load_accepted_state()
            findings = audit_plugins(requirements, live_plugins=live, accepted_state=accepted, state_warning=warning)
            plugin_items = [item for item in findings if item["id"] != "_state"]
            if not plugin_items:
                print("No hay plugins de Noctalia declarados en dotfiles.toml.")
                return 0
            # Pass the back item first so assign_unique_keys reserves 'v' without collisions.
            keys = TUI.assign_unique_keys(
                [("back", "Volver"), *[(item["id"], item["label"]) for item in plugin_items]],
                preferred={
                    "back": "v",
                    "jamesfeeder/special-workspaces": "s",
                    "noctalia/notes": "n",
                    "noctalia/timer": "t",
                    "noctalia/ai-hub": "a",
                },
            )
            plugin_keys = keys[1:]
            menu = [
                TUI.MenuItem(
                    key,
                    item["id"],
                    item["label"],
                    f"{item['source']} · {item['live_version'] or 'ausente'} ({item['live_state'] or 'ausente'})",
                )
                for key, item in zip(plugin_keys, plugin_items)
            ]
            menu.append(TUI.MenuItem(keys[0], "back", "Volver", "cerrar gestión de plugins", tone="muted"))
            selected = TUI.choose(menu, header="Plugins de Noctalia gestionados", allow_back_keys=True)
            if selected is None or selected == "back":
                break
            chosen = next(item for item in plugin_items if item["id"] == selected)
            if _manage_single_plugin(chosen, requirements[selected]):
                changed = True

    if changed and args.changed_file:
        Path(args.changed_file).write_text("1\n", encoding="utf-8")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    default_repo = str(Path(__file__).resolve().parents[1])
    parser = argparse.ArgumentParser(prog="noctalia_plugins.py")
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit")
    p_audit.add_argument("--repo", default=default_repo)
    p_audit.add_argument("--format", choices=("doctor", "json"), default="doctor")

    p_status = sub.add_parser("status")
    p_status.add_argument("--repo", default=default_repo)

    p_review = sub.add_parser("review")
    p_review.add_argument("--repo", default=default_repo)
    p_review.add_argument("--all", action="store_true")
    p_review.add_argument("--changed-file", default="")

    p_accept = sub.add_parser("accept")
    p_accept.add_argument("plugin_id")
    p_accept.add_argument("--repo", default=default_repo)

    p_enable = sub.add_parser("enable")
    p_enable.add_argument("plugin_id")
    p_enable.add_argument("--repo", default=default_repo)

    p_disable = sub.add_parser("disable")
    p_disable.add_argument("plugin_id")
    p_disable.add_argument("--repo", default=default_repo)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "audit":
        return cmd_audit(args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "review":
        return cmd_review(args)
    if args.command == "accept":
        return cmd_accept(args)
    if args.command == "enable":
        return cmd_toggle(args, "enable")
    if args.command == "disable":
        return cmd_toggle(args, "disable")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
