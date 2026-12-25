#!/usr/bin/env python3
"""Validate that AI instructions and role adapters render cleanly from ai/."""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ai_sources import instructions, roles  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify rendering without writing files.")
    parser.parse_args()

    errors: list[str] = []
    count = 0
    for platform in ("linux", "windows"):
        for client in ("claude", "codex", "antigravity"):
            try:
                text = instructions(client, platform)
                if not text.strip():
                    errors.append(f"Empty instructions for {client}/{platform}")
                count += 1
            except Exception as error:
                errors.append(f"instructions({client}, {platform}): {error}")
            # Antigravity does not use custom role files (ai/roles defines claude and codex only).
            if client == "antigravity":
                continue
            try:
                rendered_roles = roles(client, platform)
                for name, body in rendered_roles.items():
                    if not body.strip():
                        errors.append(f"Empty role {name} for {client}/{platform}")
                    if client == "codex":
                        parsed = tomllib.loads(body)
                        if not parsed.get("name") or not parsed.get("developer_instructions"):
                            errors.append(f"Invalid Codex role TOML {name} for {platform}")
                    count += 1
            except Exception as error:
                errors.append(f"roles({client}, {platform}): {error}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: {count} adaptadores validados desde ai/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
