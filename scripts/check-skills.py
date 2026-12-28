#!/usr/bin/env python3
"""Check the static structure of the shared skills and the Codex agent files."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ai_sources import EXPLICIT_SKILLS, IMPLICIT_SKILLS, USER_SKILLS, roles as render_roles  # noqa: E402

FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
MARKDOWN_LINK = re.compile(r"!?\[[^]]*]\(([^)\s]+)(?:\s+[^)]*)?\)")
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
# Claude Code frontmatter accepted in shared skills (verified: the Codex parser
# ignores unknown keys). Invocation fields must match the routing inventory.
# A fork must return one complete result in the invoking turn, so the three
# fork fields go together: `background: false` makes the turn wait, and
# `agent: Explore` has no Agent tool, so the fork cannot start background
# subagents that outlive it (observed in the Agent SDK). Explore also has no
# Edit or Write tool.
CLAUDE_FIELDS = {
    "disable-model-invocation": {"true"},
    "context": {"fork"},
    "agent": {"Explore"},
    "background": {"false"},
}
# Room for explicit user-invoked skills without relaxing model-visible context.
MAX_CATALOG_SKILLS = 24
MAX_DESCRIPTION_WORDS = 700
# Las instalaciones normales enlazan una carpeta de skill por entrada. El límite
# evita que una raíz indicada por error convierta esta comprobación en un paseo
# ilimitado por HOME, y la identidad (device, inode) corta ciclos de enlaces.
MAX_INSTALLED_SKILL_DIRECTORIES = 10_000
# Inventario deliberadamente exhaustivo. Una skill sin clasificación no debe
# llegar al perfil: su activación sería ambigua y gastaría contexto sin control.
ROUTED_SKILLS = IMPLICIT_SKILLS | EXPLICIT_SKILLS


def check_catalog_budget(skill_count: int, description_words: int) -> None:
    if skill_count > MAX_CATALOG_SKILLS:
        raise ValueError(
            f"catalog exceeds the limit of {MAX_CATALOG_SKILLS} skills"
        )
    if description_words > MAX_DESCRIPTION_WORDS:
        raise ValueError(
            "descriptions exceed the budget of "
            f"{MAX_DESCRIPTION_WORDS} words"
        )


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skills-root", type=Path, default=root / "ai/skills"
    )
    parser.add_argument(
        "--agents-root",
        type=Path,
        default=None,
        help="directory of deployed Codex TOML agents; if omitted, validates roles rendered from ai/roles",
    )
    parser.add_argument(
        "--required-agent",
        action="append",
        default=[],
        metavar="NAME",
        help="agent name that must be present; repeatable",
    )
    parser.add_argument(
        "--installed-skills-root",
        action="append",
        type=Path,
        default=[],
        metavar="PATH",
        help=(
            "root directory of installed skills; repeatable to detect "
            "duplicate names without validating the local catalog"
        ),
    )
    return parser.parse_args()


def parse_frontmatter(path: Path) -> dict[str, str]:
    match = FRONTMATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError("missing or malformed YAML frontmatter")
    values: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if not line or line.lstrip().startswith("#"):
            continue
        if ":" not in line or line.startswith((" ", "\t", "-")):
            raise ValueError(
                "frontmatter must contain only simple name/description pairs"
            )
        key, value = line.split(":", 1)
        if key in values:
            raise ValueError(f"duplicate frontmatter key: {key}")
        if key in CLAUDE_FIELDS:
            # Claude-only fields; Codex ignores unknown frontmatter keys.
            if value.strip() not in CLAUDE_FIELDS[key]:
                raise ValueError(f"unsupported value for {key}")
            values[key] = value.strip()
            continue
        if key not in {"name", "description"}:
            raise ValueError(f"disallowed frontmatter key: {key}")
        values[key] = parse_yaml_string(value, key)
    fork_fields = {"context", "agent", "background"} & set(values)
    if fork_fields and len(fork_fields) < 3:
        raise ValueError(
            "context: fork, agent: Explore, and background: false must always be used together"
        )
    if not {"name", "description"} <= set(values) or not values.get("name") or not values.get("description"):
        raise ValueError("frontmatter requires non-empty name and description")
    if not SKILL_NAME.fullmatch(values["name"]) or len(values["name"]) > 64:
        raise ValueError("name must be valid kebab-case up to 64 characters")
    if len(values["description"]) > 1024 or any(
        marker in values["description"] for marker in "<>"
    ):
        raise ValueError("description exceeds limits or contains < >")
    return values


def parse_yaml_string(raw: str, key: str) -> str:
    """Validate the scalar subset used by local frontmatter."""
    value = raw.strip()
    if not value:
        raise ValueError(f"{key} cannot be empty")
    if value.startswith('"'):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid YAML in {key}: {error.msg}") from error
        if not isinstance(parsed, str):
            raise ValueError(f"{key} must be text")
        return parsed.strip()
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise ValueError(f"invalid YAML in {key}: unterminated quote")
        inner = value[1:-1]
        if "'" in inner.replace("''", ""):
            raise ValueError(f"invalid YAML in {key}: unescaped single quote")
        return inner.replace("''", "'").strip()

    lowered = value.casefold()
    if lowered in {"null", "true", "false", "yes", "no", "on", "off", "~"}:
        raise ValueError(f"{key} must be text, not a reserved scalar")
    if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", value):
        raise ValueError(f"{key} must be text, not a number")
    if value.startswith(("[", "{", "&", "*", "!", "|", ">", "- ", "? ")):
        raise ValueError(f"{key} uses an unsupported YAML construct")
    if re.search(r":(?:\s|$)|\s#", value):
        raise ValueError(f"{key} must be quoted to use ':' or comments")
    return value


def parse_installed_skill_name(path: Path) -> str:
    """Extract only name from the frontmatter of an external installed skill."""
    with path.open(encoding="utf-8") as document:
        header = document.read(64 * 1024)
    match = FRONTMATTER.match(header)
    if not match:
        raise ValueError("missing or malformed YAML frontmatter")
    names: list[str] = []
    for line in match.group(1).splitlines():
        if line.startswith((" ", "\t", "-")) or ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key == "name":
            names.append(parse_yaml_string(value, "name"))
    if len(names) != 1:
        raise ValueError("frontmatter requires a single non-empty name")
    return names[0]


def discover_installed_skill_descriptors(
    root: Path, *, max_directories: int = MAX_INSTALLED_SKILL_DIRECTORIES
) -> list[Path]:
    """Find SKILL.md under an explicit root, following directory symlinks.

    Two symlinks exposing the same skill still count as two entries.
    Once a skill is found, its internal resources are not traversed. Directory
    symlinks must point to a skill, not to arbitrary containers.
    """
    if not root.is_dir():
        raise ValueError("installed root is not an accessible directory")
    pending = [root]
    visited: set[tuple[int, int]] = set()
    descriptors: list[Path] = []
    while pending:
        directory = pending.pop()
        descriptor = directory / "SKILL.md"
        try:
            if descriptor.is_file():
                descriptors.append(descriptor)
                continue
            if directory.is_symlink():
                raise ValueError(
                    f"installed symlink without direct SKILL.md: {directory}; "
                    "will not traverse its target"
                )
            status = directory.stat()
        except OSError as error:
            raise ValueError(f"could not traverse {directory}: {error}") from error
        identity = (status.st_dev, status.st_ino)
        if identity in visited:
            continue
        visited.add(identity)
        if len(visited) > max_directories:
            raise ValueError(
                "installed root exceeds the limit of "
                f"{max_directories} traversed directories"
            )
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.name == "SKILL.md":
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=True):
                            pending.append(Path(entry.path))
                    except OSError:
                        # Un enlace roto o una entrada que desaparece no es una
                        # skill legible y no debe bloquear las demás entradas.
                        continue
        except OSError as error:
            raise ValueError(f"could not list {directory}: {error}") from error
    return descriptors


def check_installed_skill_names(roots: list[Path]) -> list[str]:
    """Return duplicate name errors across installed skill directories."""
    names: dict[str, Path] = {}
    failures: list[str] = []
    for root in roots:
        try:
            descriptors = discover_installed_skill_descriptors(root)
        except (OSError, ValueError) as error:
            failures.append(f"{root}: {error}")
            continue
        for descriptor in sorted(descriptors):
            try:
                name = parse_installed_skill_name(descriptor)
                if name in names:
                    failures.append(
                        f"duplicate installed name {name}: {descriptor} and {names[name]}"
                    )
                else:
                    names[name] = descriptor
            except (OSError, ValueError) as error:
                failures.append(f"{descriptor}: {error}")
    return failures


def check_agent(path: Path) -> str:
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    for key in ("name", "description", "developer_instructions"):
        if not isinstance(document.get(key), str) or not document[key].strip():
            raise ValueError(f"missing required text: {key}")
    if document["name"] != path.stem:
        raise ValueError(f"name {document['name']} does not match {path.stem}")
    if (
        document["name"].startswith("reviewer-")
        and document.get("sandbox_mode") != "read-only"
    ):
        raise ValueError("every reviewer must declare sandbox_mode = read-only")
    if (
        document["name"].startswith("reviewer-")
        and "model" in document
    ):
        raise ValueError("every reviewer must inherit the main model: remove model")
    if (
        document["name"].startswith("reviewer-")
        and document.get("model_reasoning_effort") != "high"
    ):
        raise ValueError("every reviewer must declare model_reasoning_effort = high")
    return document["name"]


def check_links(skill: Path, document: Path) -> None:
    content = document.read_text(encoding="utf-8")
    content = re.sub(r"^```[^\n]*\n.*?^```[^\n]*(?:\n|$)", "", content, flags=re.M | re.S)
    content = re.sub(r"`+[^`]*`+", "", content)
    for target in MARKDOWN_LINK.findall(content):
        target = target.strip("<>").split("#", 1)[0]
        if not target or "://" in target or target.startswith(("#", "/", "mailto:")):
            continue
        resolved = (document.parent / target).resolve()
        if skill not in resolved.parents and resolved != skill:
            raise ValueError(f"reference outside skill: {target}")
        if not resolved.exists():
            raise ValueError(f"missing relative reference: {target}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        # Windows pipes default to the ANSI code page (cp1252); report in UTF-8.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    failures: list[str] = []
    names: dict[str, Path] = {}
    description_words = 0
    for skill in sorted(path for path in args.skills_root.iterdir() if path.is_dir()):
        try:
            descriptor = skill / "SKILL.md"
            if not descriptor.is_file():
                raise ValueError("missing SKILL.md")
            frontmatter = parse_frontmatter(descriptor)
            if frontmatter["name"] != skill.name:
                raise ValueError(
                    f"folder {skill.name} does not match name {frontmatter['name']}"
                )
            if frontmatter["name"] in names:
                raise ValueError(f"duplicate name with {names[frontmatter['name']]}")
            names[frontmatter["name"]] = skill
            # User skills carry `disable-model-invocation: true`, so only
            # model-visible skills (implicit and named) spend startup budget.
            if skill.name not in USER_SKILLS:
                description_words += len(frontmatter["description"].split())
            if skill.name not in ROUTED_SKILLS:
                raise ValueError("skill is not listed in the routing inventory")
            if (skill.name in USER_SKILLS) != ("disable-model-invocation" in frontmatter):
                raise ValueError(
                    "disable-model-invocation: true must mark user skills exactly"
                )
            for markdown in skill.rglob("*.md"):
                check_links(skill, markdown)
        except (OSError, ValueError) as error:
            failures.append(f"{skill}: {error}")
    try:
        check_catalog_budget(len(names), description_words)
    except ValueError as error:
        failures.append(f"catalog: {error}")
    agent_names: dict[str, str] = {}
    if args.agents_root is not None:
        for agent in sorted(args.agents_root.glob("*.toml")):
            try:
                name = check_agent(agent)
                if name in agent_names:
                    raise ValueError(f"duplicate name with {agent_names[name]}")
                agent_names[name] = str(agent)
            except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
                failures.append(f"{agent}: invalid TOML: {error}")
    else:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="check-skills-agents-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            for filename, content in render_roles("codex", "linux").items():
                agent = tmp_path / filename
                agent.write_text(content, encoding="utf-8")
                try:
                    name = check_agent(agent)
                    if name in agent_names:
                        raise ValueError(f"duplicate name with {agent_names[name]}")
                    agent_names[name] = f"ai/roles/{filename}"
                except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
                    failures.append(f"ai/roles/{filename}: invalid TOML: {error}")
    missing_agents = set(args.required_agent) - set(agent_names)
    if missing_agents:
        failures.append(
            "missing required agents: " + ", ".join(sorted(missing_agents))
        )
    failures.extend(check_installed_skill_names(args.installed_skills_root))
    if failures:
        print("✗ Invalid Codex skills:", file=sys.stderr)
        print("\n".join(f"- {failure}" for failure in failures), file=sys.stderr)
        return 1
    canonical_skills_root = (
        Path(__file__).resolve().parents[1] / "ai/skills"
    ).resolve()
    missing = ROUTED_SKILLS - set(names)
    if args.skills_root.resolve() == canonical_skills_root and missing:
        print("✗ Invalid Codex skills:", file=sys.stderr)
        print(
            "- missing skills from routing inventory: " + ", ".join(sorted(missing)),
            file=sys.stderr,
        )
        return 1
    print(f"✓ {len(names)} Codex skills and {len(agent_names)} TOML agents valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
