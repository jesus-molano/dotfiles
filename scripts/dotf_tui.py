#!/usr/bin/env python3
"""Shared ANSI 0-15 TUI widgets, mnemonic highlighting, and dashboard views for dotf."""

from __future__ import annotations

import argparse
import csv
import fcntl
import io
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tomllib
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence, TextIO

RESET = "\033[0m"
BOLD = "\033[1m"

FG_RED = "\033[31m"
FG_GREEN = "\033[32m"
FG_YELLOW = "\033[33m"
FG_BLUE = "\033[34m"
FG_CYAN = "\033[36m"
FG_WHITE = "\033[37m"
FG_BRIGHT_BLACK = "\033[90m"

STYLE_ACCENT_KEY = "\033[1;4;33m"
STYLE_DANGER_KEY = "\033[1;4;31m"
STYLE_MUTED_KEY = "\033[2;4;33m"
STYLE_CURSOR = "\033[1;36m"
STYLE_BADGE_IDLE = "\033[1;33m"
STYLE_BADGE_ACTIVE = "\033[1;7;33m"
STYLE_BADGE_MUTED = "\033[2;33m"
STYLE_MUTED = FG_BRIGHT_BLACK
STYLE_OK = "\033[1;32m"
STYLE_WARN = "\033[1;33m"
STYLE_ERROR = "\033[1;31m"
STYLE_HEADER = "\033[1;34m"
STYLE_RULE = FG_BLUE

ANSI_RE = re.compile(r"\033\[[0-9;?]*[A-Za-z]")
WORD_BOUNDARY_CHARS = frozenset(" -_/(")
DEFAULT_FALLBACK_KEYS = "abcdefghijklmnopqrstuvwxyz123456789"


@dataclass(frozen=True)
class MenuItem:
    key: str
    value: str
    label: str
    description: str = ""
    icon: str = ""
    tone: str = "default"


def color_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return os.environ.get("TERM") != "dumb"


def ascii_mode() -> bool:
    return os.environ.get("DOTF_ASCII") == "1" or os.environ.get("TERM") == "dumb"


def gum_theme_env() -> dict[str, str]:
    """Map gum styling to terminal ANSI 0-15 slots so Noctalia/Ghostty themes apply automatically."""
    if not color_enabled():
        return {}
    return {
        "GUM_CHOOSE_CURSOR_FOREGROUND": "6",
        "GUM_CHOOSE_HEADER_FOREGROUND": "4",
        "GUM_CHOOSE_SELECTED_FOREGROUND": "6",
        "GUM_CONFIRM_PROMPT_FOREGROUND": "4",
        "GUM_CONFIRM_SELECTED_FOREGROUND": "0",
        "GUM_CONFIRM_SELECTED_BACKGROUND": "6",
        "GUM_CONFIRM_UNSELECTED_FOREGROUND": "7",
        "GUM_CONFIRM_UNSELECTED_BACKGROUND": "8",
        "GUM_INPUT_PROMPT_FOREGROUND": "6",
        "GUM_INPUT_CURSOR_FOREGROUND": "3",
        "GUM_INPUT_HEADER_FOREGROUND": "4",
        "GUM_INPUT_PLACEHOLDER_FOREGROUND": "8",
        "GUM_SPIN_SPINNER_FOREGROUND": "6",
        "GUM_SPIN_TITLE_FOREGROUND": "7",
        "GUM_PAGER_LINE_NUMBER_FOREGROUND": "8",
        "GUM_PAGER_MATCH_FOREGROUND": "3",
        "GUM_PAGER_MATCH_HIGH_FOREGROUND": "0",
        "GUM_PAGER_MATCH_HIGH_BACKGROUND": "3",
        "GUM_PAGER_HELP_FOREGROUND": "8",
        "GUM_TABLE_BORDER_FOREGROUND": "4",
        "GUM_TABLE_HEADER_FOREGROUND": "6",
        "GUM_TABLE_SELECTED_FOREGROUND": "3",
    }


def _gum_available() -> bool:
    return shutil.which("gum") is not None


def _gum_env() -> dict[str, str]:
    env = dict(os.environ)
    if color_enabled():
        # Force ANSI preservation when stdout is captured into a pipe for styling/table helpers.
        env["CLICOLOR_FORCE"] = "1"
    env.update(gum_theme_env())
    return env


def _fold_preserve_case(ch: str) -> str:
    decomposed = unicodedata.normalize("NFD", ch)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def fold_char(ch: str) -> str:
    return _fold_preserve_case(ch).casefold()


def find_mnemonic_index(label: str, key: str) -> int | None:
    if not label or not key:
        return None
    target = fold_char(key)
    if len(target) != 1:
        return None
    fallback: int | None = None
    for idx, ch in enumerate(label):
        if fold_char(ch) != target:
            continue
        if idx == 0 or label[idx - 1] in WORD_BOUNDARY_CHARS:
            return idx
        if fallback is None:
            fallback = idx
    return fallback


def highlight_mnemonic(
    label: str,
    key: str,
    base_style: str = "",
    key_style: str = STYLE_ACCENT_KEY,
) -> str:
    """Underline and highlight only the mnemonic character while preserving base_style."""
    if not color_enabled():
        return label
    idx = find_mnemonic_index(label, key)
    if idx is None:
        return f"{base_style}{label}{RESET}" if base_style else label
    prefix = label[:idx]
    char = label[idx]
    suffix = label[idx + 1 :]
    parts: list[str] = []
    if prefix:
        parts.append(f"{base_style}{prefix}{RESET}" if base_style else prefix)
    parts.append(f"{key_style}{char}{RESET}")
    if suffix:
        parts.append(f"{base_style}{suffix}{RESET}" if base_style else suffix)
    return "".join(parts)


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _char_width(ch: str) -> int:
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def display_width(text: str) -> int:
    return sum(_char_width(ch) for ch in strip_ansi(text))


def truncate_display(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    ellipsis = "..." if ascii_mode() else "…"
    ellipsis_w = display_width(ellipsis)
    if max_width <= ellipsis_w:
        return ellipsis[:max_width]
    limit = max_width - ellipsis_w
    used = 0
    out: list[str] = []
    for ch in text:
        w = _char_width(ch)
        if used + w > limit:
            break
        out.append(ch)
        used += w
    return "".join(out) + ellipsis


def assign_unique_keys(
    items: Sequence[tuple[str, str]],
    preferred: dict[str, str] | None = None,
) -> list[str]:
    """Assign a unique single-character shortcut to each (value, label) pair."""
    used: set[str] = set()
    assigned: list[str] = []
    preferred = preferred or {}
    for value, label in items:
        candidate: str | None = None
        pref = preferred.get(value)
        if pref:
            norm = fold_char(pref)
            if len(norm) == 1 and norm in DEFAULT_FALLBACK_KEYS and norm not in used:
                candidate = norm
        if candidate is None:
            word_starts = [
                ch for idx, ch in enumerate(label)
                if idx == 0 or label[idx - 1] in WORD_BOUNDARY_CHARS
            ]
            for ch in (*word_starts, *label, *value, *DEFAULT_FALLBACK_KEYS):
                norm = fold_char(ch)
                if len(norm) == 1 and norm in DEFAULT_FALLBACK_KEYS and norm not in used:
                    candidate = norm
                    break
        if candidate is None:
            raise ValueError(f"No available shortcut keys for {value!r}")
        used.add(candidate)
        assigned.append(candidate)
    return assigned


def _terminal_width(default: int = 80, stream: TextIO | None = None) -> int:
    # Query stderr/stdin before stdout because callers often run dotf_tui inside $(...).
    candidates: list[TextIO] = []
    if stream is not None:
        candidates.append(stream)
    candidates.extend([sys.stderr, sys.stdin, sys.stdout])
    for candidate in candidates:
        try:
            cols = os.get_terminal_size(candidate.fileno()).columns
            if cols > 0:
                return max(32, cols)
        except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
            continue
    env_cols = os.environ.get("COLUMNS", "")
    if env_cols.isdigit() and int(env_cols) > 0:
        return max(32, int(env_cols))
    return max(32, default)


def _style(text: str, code: str) -> str:
    if not color_enabled() or not code:
        return text
    return f"{code}{text}{RESET}"


def _glyph(nerd: str, plain: str) -> str:
    return plain if ascii_mode() else nerd


@contextmanager
def raw_terminal(
    fd: int,
    out: TextIO,
    *,
    hide_cursor: bool = True,
    raw_input: bool = False,
) -> Iterator[None]:
    """Disable echo/canonical/signals while keeping OPOST and restoring terminal state on exit or signal."""
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    if raw_input:
        # Keep OPOST so choose() newlines translate normally, while passing CR/Ctrl+S/Ctrl+Q straight to child TUIs.
        new[0] &= ~(termios.ICRNL | termios.IXON)
    new[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
    if raw_input:
        new[3] &= ~termios.IEXTEN
    new[6][termios.VMIN] = 1
    new[6][termios.VTIME] = 0
    restored = False

    def restore() -> None:
        nonlocal restored
        if restored:
            return
        restored = True
        try:
            if out.isatty():
                out.write("\033[?25h")
                out.flush()
        except (OSError, ValueError):
            pass
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except termios.error:
            pass

    prev_handlers: dict[int, Any] = {}
    in_main_thread = threading.current_thread() is threading.main_thread()
    if in_main_thread:
        def _handle_signal(signum: int, _frame: Any) -> None:
            restore()
            signal.signal(signum, prev_handlers.get(signum, signal.SIG_DFL))
            os.kill(os.getpid(), signum)

        for sig in (signal.SIGTERM, signal.SIGHUP):
            prev_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, _handle_signal)

    try:
        # Flush buffered type-ahead so keys pressed during prior commands cannot trigger options.
        termios.tcsetattr(fd, termios.TCSAFLUSH, new)
        try:
            if hide_cursor and out.isatty():
                out.write("\033[?25l")
                out.flush()
        except (OSError, ValueError):
            pass
        yield
    finally:
        if in_main_thread:
            for sig, handler in prev_handlers.items():
                signal.signal(sig, handler)
        restore()


def _read_byte_timeout(fd: int, timeout: float) -> bytes:
    ready, _, _ = select.select([fd], [], [], timeout)
    if not ready:
        return b""
    return os.read(fd, 1)


def _drain_csi(fd: int) -> bytes:
    buf = bytearray()
    for _ in range(16):
        b = _read_byte_timeout(fd, 0.04)
        if not b:
            break
        buf.extend(b)
        if 0x40 <= b[0] <= 0x7E:
            break
    return bytes(buf)


def read_key(fd: int, *, preserve_case: bool = False) -> str:
    first = os.read(fd, 1)
    if not first:
        return "eof"
    if first == b"\x1b":
        second = _read_byte_timeout(fd, 0.04)
        if not second:
            return "esc"
        if second == b"[":
            seq = _drain_csi(fd)
            mapping = {
                b"A": "up",
                b"B": "down",
                b"C": "right",
                b"D": "left",
                b"H": "home",
                b"F": "end",
                b"Z": "shift_tab",
            }
            if seq in mapping:
                return mapping[seq]
            if seq in (b"1~", b"7~"):
                return "home"
            if seq in (b"4~", b"8~"):
                return "end"
            return "unknown"
        if second == b"O":
            third = _read_byte_timeout(fd, 0.04)
            return {
                b"A": "up",
                b"B": "down",
                b"C": "right",
                b"D": "left",
                b"H": "home",
                b"F": "end",
            }.get(third, "unknown")
        return "unknown"
    if first in (b"\r", b"\n"):
        return "enter"
    if first == b" ":
        return "space"
    if first == b"\t":
        return "tab"
    if first in (b"\x7f", b"\x08"):
        return "backspace"
    if first == b"\x03":
        return "ctrl_c"
    if first == b"\x04":
        return "ctrl_d"
    lead = first[0]
    if lead >= 0xC0:
        if lead >= 0xF0:
            needed = 3
        elif lead >= 0xE0:
            needed = 2
        else:
            needed = 1
        raw = bytearray(first)
        for _ in range(needed):
            nxt = _read_byte_timeout(fd, 0.04)
            if not nxt:
                break
            raw.extend(nxt)
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "unknown"
        if not decoded:
            return "unknown"
        return _fold_preserve_case(decoded) if preserve_case else fold_char(decoded)
    if 0x20 <= lead <= 0x7E:
        text = first.decode("ascii")
        return text if preserve_case else text.lower()
    return "unknown"


def _clear_lines(stream: TextIO, line_count: int) -> None:
    if line_count <= 0:
        return
    try:
        is_tty = stream.isatty()
    except OSError:
        is_tty = False
    if not is_tty:
        return
    stream.write(f"\033[{line_count}A\r\033[J")
    stream.flush()


def _validate_unique_keys(items: Sequence[MenuItem], *, case_sensitive: bool = False) -> dict[str, int]:
    key_map: dict[str, int] = {}
    if not case_sensitive:
        for idx, item in enumerate(items):
            norm = fold_char(item.key)
            if len(norm) != 1:
                raise ValueError(f"Invalid key for {item.label!r}: {item.key!r}")
            if norm in key_map:
                raise ValueError(f"Duplicate key {item.key!r} on {item.label!r}")
            key_map[norm] = idx
        return key_map

    folded_counts: dict[str, int] = {}
    for item in items:
        norm = _fold_preserve_case(item.key)
        if len(norm) != 1:
            raise ValueError(f"Invalid key for {item.label!r}: {item.key!r}")
        folded = norm.casefold()
        folded_counts[folded] = folded_counts.get(folded, 0) + 1
    for idx, item in enumerate(items):
        norm = _fold_preserve_case(item.key)
        if norm in key_map:
            raise ValueError(f"Duplicate key {item.key!r} on {item.label!r}")
        key_map[norm] = idx
    # Alias opposite case only for non-colliding keys (e.g. D/d -> diff while s != S).
    for idx, item in enumerate(items):
        norm = _fold_preserve_case(item.key)
        if folded_counts.get(norm.casefold(), 0) == 1:
            for alias in (norm.lower(), norm.upper()):
                if len(alias) == 1 and alias not in key_map:
                    key_map[alias] = idx
    return key_map


def _item_styles(tone: str, focused: bool) -> tuple[str, str, str]:
    if tone == "muted":
        base = "\033[1;90m" if focused else STYLE_MUTED
        key_style = STYLE_ACCENT_KEY if focused else STYLE_MUTED_KEY
        badge_style = STYLE_BADGE_ACTIVE if focused else STYLE_BADGE_MUTED
    elif tone == "danger":
        base = "\033[1;31m" if focused else FG_RED
        key_style = STYLE_DANGER_KEY
        badge_style = "\033[1;7;31m" if focused else "\033[1;31m"
    elif tone == "warn":
        base = "\033[1;33m" if focused else FG_YELLOW
        key_style = STYLE_ACCENT_KEY
        badge_style = STYLE_BADGE_ACTIVE if focused else STYLE_BADGE_IDLE
    else:
        base = "\033[1;37m" if focused else ""
        key_style = STYLE_ACCENT_KEY
        badge_style = STYLE_BADGE_ACTIVE if focused else STYLE_BADGE_IDLE
    return base, key_style, badge_style


def _render_header_lines(header: str, cols: int) -> list[str]:
    if not header:
        return []
    title = truncate_display(header, max(10, cols - 2))
    rule_len = max(8, min(cols - 2, max(28, display_width(title) + 2)))
    rule_char = "-" if ascii_mode() else "─"
    return [
        f" {_style(title, STYLE_HEADER)}",
        f" {_style(rule_char * rule_len, STYLE_RULE)}",
    ]


def _render_menu_line(
    item: MenuItem,
    focused: bool,
    label_width: int,
    cols: int,
    checkbox: bool | None = None,
) -> str:
    max_cols = max(24, cols - 1)
    cursor_glyph = _glyph("❯", ">") if focused else " "
    cursor = _style(cursor_glyph, STYLE_CURSOR) if focused else " "

    prefix_parts = [f" {cursor}"]
    if checkbox is not None:
        if checkbox:
            box = _glyph("◉", "[x]")
            prefix_parts.append(_style(box, STYLE_OK))
        else:
            box = _glyph("○", "[ ]")
            prefix_parts.append(_style(box, STYLE_MUTED))

    base_style, key_style, badge_style = _item_styles(item.tone, focused)
    badge_text = f" {item.key} " if focused else f"[{item.key}]"
    prefix_parts.append(_style(badge_text, badge_style))

    icon_text = ""
    if item.icon and not ascii_mode():
        icon_text = f"{item.icon} "
        prefix_parts.append(_style(icon_text.rstrip(), STYLE_CURSOR if focused else STYLE_MUTED))

    prefix_str = " ".join(prefix_parts) + " "
    prefix_w = display_width(prefix_str)
    avail = max(8, max_cols - prefix_w)

    if item.description and avail > 18:
        target_label_w = min(label_width, max(10, avail // 2))
        shown_label = truncate_display(item.label, target_label_w)
        pad = max(0, target_label_w - display_width(shown_label))
        styled_label = highlight_mnemonic(shown_label, item.key, base_style, key_style)
        desc_space = avail - display_width(shown_label) - pad - 2
        if desc_space >= 4:
            shown_desc = truncate_display(item.description, desc_space)
            desc_style = FG_WHITE if focused else STYLE_MUTED
            return f"{prefix_str}{styled_label}{' ' * pad}  {_style(shown_desc, desc_style)}"
        return f"{prefix_str}{styled_label}"

    shown_label = truncate_display(item.label, avail)
    styled_label = highlight_mnemonic(shown_label, item.key, base_style, key_style)
    return f"{prefix_str}{styled_label}"


def _format_hint(text: str, cols: int) -> str:
    clipped = truncate_display(text, max(16, cols - 2))
    return f" {_style(clipped, STYLE_MUTED)}"


def _choose_lines(
    items: Sequence[MenuItem],
    index: int,
    header: str,
    hint: str,
    allow_back_keys: bool,
    cols: int,
) -> list[str]:
    lines = _render_header_lines(header, cols)
    label_width = max((display_width(item.label) for item in items), default=12)
    for idx, item in enumerate(items):
        lines.append(_render_menu_line(item, idx == index, label_width, cols))
    lines.append("")
    if not hint:
        esc_label = "Esc back" if allow_back_keys else "Esc quit"
        arrows = _glyph("↑/↓", "up/down")
        sep = _glyph("·", "|")
        hint = f"{arrows} move {sep} Enter open {sep} press underlined key {sep} {esc_label}"
    lines.append(_format_hint(hint, cols))
    return lines


def choose(
    items: Sequence[MenuItem],
    header: str = "",
    hint: str = "",
    allow_back_keys: bool = False,
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
    case_sensitive: bool = False,
) -> str | None:
    """Interactive single-key + arrow menu returning the selected value or None on cancel."""
    if not items:
        return None
    key_map = _validate_unique_keys(items, case_sensitive=case_sensitive)
    out = stream if stream is not None else sys.stderr
    index = 0
    fd = sys.stdin.fileno() if key_reader is None else -1
    reader = (
        key_reader
        if key_reader is not None
        else lambda read_fd: read_key(read_fd, preserve_case=case_sensitive)
    )

    def render_and_wait() -> str | None:
        nonlocal index
        prev_lines = 0
        while True:
            cols = _terminal_width(stream=out)
            lines = _choose_lines(items, index, header, hint, allow_back_keys, cols)
            if prev_lines:
                _clear_lines(out, prev_lines)
            out.write("\n".join(lines) + "\n")
            out.flush()
            prev_lines = len(lines)

            raw_key = reader(fd)
            if len(raw_key) == 1:
                key = _fold_preserve_case(raw_key) if case_sensitive else fold_char(raw_key)
            else:
                key = raw_key
            if key in key_map:
                _clear_lines(out, prev_lines)
                return items[key_map[key]].value
            if key == "enter":
                _clear_lines(out, prev_lines)
                return items[index].value
            if key in ("esc", "ctrl_c", "ctrl_d", "eof") or (allow_back_keys and key == "backspace"):
                _clear_lines(out, prev_lines)
                return None
            if key in ("down", "tab") or (key.lower() == "j" and "j" not in key_map and "J" not in key_map):
                index = (index + 1) % len(items)
            elif key in ("up", "shift_tab") or (key.lower() == "k" and "k" not in key_map and "K" not in key_map):
                index = (index - 1) % len(items)
            elif key == "home":
                index = 0
            elif key == "end":
                index = len(items) - 1

    if key_reader is None:
        with raw_terminal(fd, out):
            return render_and_wait()
    return render_and_wait()


def _confirm_button(key: str, label: str, active: bool, affirmative: bool) -> str:
    if active:
        code = "32" if affirmative else "31"
        base = f"\033[1;7;{code}m"
        key_style = f"\033[1;4;7;{code}m"
        return f"{_style(' ', base)}{highlight_mnemonic(label, key, base, key_style)}{_style(' ', base)}"
    badge = _style(f"[{key}]", STYLE_BADGE_IDLE)
    text = highlight_mnemonic(label, key, "", STYLE_ACCENT_KEY)
    return f"{badge} {text}"


def _confirm_lines(
    prompt: str,
    selected: bool,
    affirmative: str,
    negative: str,
    cols: int,
) -> list[str]:
    title = truncate_display(prompt, max(12, cols - 4))
    yes_btn = _confirm_button("y", affirmative, selected, True)
    no_btn = _confirm_button("n", negative, not selected, False)
    sep = _glyph("·", "|")
    arrows = _glyph("←/→", "left/right")
    hint = f"press Y or N {sep} {arrows} toggle {sep} Enter confirm {sep} Esc cancel"
    return [
        f" {_style('?', STYLE_CURSOR)} {_style(title, BOLD)}",
        f"   {yes_btn}   {no_btn}",
        _format_hint(hint, cols),
    ]


def confirm(
    prompt: str,
    default: bool = False,
    affirmative: str = "Yes",
    negative: str = "No",
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> bool | None:
    """Interactive yes/no confirmation supporting y/n hotkeys and arrow toggling."""
    out = stream if stream is not None else sys.stderr
    selected = bool(default)
    fd = sys.stdin.fileno() if key_reader is None else -1
    reader = key_reader if key_reader is not None else read_key

    def summarize(result: bool | None) -> None:
        if result is True:
            mark = _style(_glyph("✓", "+"), STYLE_OK)
            answer = _style(affirmative, STYLE_OK)
        elif result is False:
            mark = _style(_glyph("·", "-"), STYLE_MUTED)
            answer = _style(negative, STYLE_MUTED)
        else:
            mark = _style(_glyph("·", "-"), STYLE_MUTED)
            answer = _style("cancelled", STYLE_MUTED)
        sep = _glyph("·", "-")
        out.write(f" {mark} {prompt} {sep} {answer}\n")
        out.flush()

    def render_and_wait() -> bool | None:
        nonlocal selected
        prev_lines = 0
        while True:
            cols = _terminal_width(stream=out)
            lines = _confirm_lines(prompt, selected, affirmative, negative, cols)
            if prev_lines:
                _clear_lines(out, prev_lines)
            out.write("\n".join(lines) + "\n")
            out.flush()
            prev_lines = len(lines)

            raw_key = reader(fd)
            key = fold_char(raw_key) if len(raw_key) == 1 else raw_key
            if key == "y":
                _clear_lines(out, prev_lines)
                summarize(True)
                return True
            if key == "n":
                _clear_lines(out, prev_lines)
                summarize(False)
                return False
            if key == "enter":
                _clear_lines(out, prev_lines)
                summarize(selected)
                return selected
            if key in ("esc", "ctrl_c", "ctrl_d", "eof"):
                _clear_lines(out, prev_lines)
                summarize(None)
                return None
            if key in ("left", "right", "tab", "shift_tab", "h", "l"):
                selected = not selected

    if key_reader is None:
        with raw_terminal(fd, out):
            return render_and_wait()
    return render_and_wait()


def _multiselect_lines(
    items: Sequence[MenuItem],
    index: int,
    active: set[str],
    header: str,
    hint: str,
    cols: int,
) -> list[str]:
    lines = _render_header_lines(header, cols)
    label_width = max((display_width(item.label) for item in items), default=12)
    for idx, item in enumerate(items):
        lines.append(
            _render_menu_line(
                item,
                idx == index,
                label_width,
                cols,
                checkbox=item.value in active,
            )
        )
    lines.append("")
    if not hint:
        arrows = _glyph("↑/↓", "up/down")
        sep = _glyph("·", "|")
        count = len(active)
        hint = (
            f"{arrows} move {sep} key/Space toggle {sep} "
            f"Enter confirm ({count} selected) {sep} Esc cancel"
        )
    lines.append(_format_hint(hint, cols))
    return lines


def multiselect(
    items: Sequence[MenuItem],
    selected: Sequence[str] = (),
    header: str = "",
    hint: str = "",
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> list[str] | None:
    """Interactive multi-select checklist with instant single-key toggling."""
    if not items:
        return []
    key_map = _validate_unique_keys(items)
    out = stream if stream is not None else sys.stderr
    index = 0
    valid_values = {item.value for item in items}
    active = {val for val in selected if val in valid_values}
    fd = sys.stdin.fileno() if key_reader is None else -1
    reader = key_reader if key_reader is not None else read_key

    def render_and_wait() -> list[str] | None:
        nonlocal index
        prev_lines = 0
        while True:
            cols = _terminal_width(stream=out)
            lines = _multiselect_lines(items, index, active, header, hint, cols)
            if prev_lines:
                _clear_lines(out, prev_lines)
            out.write("\n".join(lines) + "\n")
            out.flush()
            prev_lines = len(lines)

            raw_key = reader(fd)
            key = fold_char(raw_key) if len(raw_key) == 1 else raw_key
            if key in key_map:
                target_idx = key_map[key]
                index = target_idx
                val = items[target_idx].value
                if val in active:
                    active.remove(val)
                else:
                    active.add(val)
                continue
            if key == "space":
                val = items[index].value
                if val in active:
                    active.remove(val)
                else:
                    active.add(val)
                continue
            if key == "enter":
                _clear_lines(out, prev_lines)
                return [item.value for item in items if item.value in active]
            if key in ("esc", "ctrl_c", "ctrl_d", "eof"):
                _clear_lines(out, prev_lines)
                return None
            if key in ("down", "tab") or (key == "j" and "j" not in key_map):
                index = (index + 1) % len(items)
            elif key in ("up", "shift_tab") or (key == "k" and "k" not in key_map):
                index = (index - 1) % len(items)
            elif key == "home":
                index = 0
            elif key == "end":
                index = len(items) - 1

    if key_reader is None:
        with raw_terminal(fd, out):
            return render_and_wait()
    return render_and_wait()


def pause(
    message: str = "Press any key to return to the menu...",
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> None:
    out = stream if stream is not None else sys.stderr
    prompt = f"\n {_style(message, STYLE_MUTED)}"
    if key_reader is not None:
        out.write(prompt)
        out.flush()
        key_reader(-1)
        out.write("\n")
        out.flush()
        return
    if sys.stdin.isatty():
        fd = sys.stdin.fileno()
        # Enter raw mode (TCSAFLUSH) before printing so a fast key pressed after
        # seeing the prompt is not echoed and then flushed away before read_key().
        with raw_terminal(fd, out):
            out.write(prompt)
            out.flush()
            read_key(fd)
        out.write("\r\033[2K")
        out.flush()
        return
    out.write(prompt)
    out.flush()
    try:
        input()
    except EOFError:
        pass
    out.write("\n")
    out.flush()


_TERMINAL_QUERY_RE = re.compile(rb"\x1b\]11;\?(?:\x1b\\|\x07)|\x1b\[6n")
_TERMINAL_REPLY_RE = re.compile(rb"\x1b\]11;[^\x07\x1b]*(?:\x1b\\|\x07)|\x1b\[\d+;\d+R")
_BUBBLETEA_TEARDOWN_TAIL_RE = re.compile(rb"(?:\x1b\[\?100[0236]l|\x1b\[\?2004l|\x1b\[2K|\r)+")
_CHEZMOI_CHOICE_LINE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(?:/[A-Za-z][A-Za-z0-9-]*)+$")
_CHEZMOI_QUESTION_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("changed", re.compile(r"^(?P<target>.+) has changed since chezmoi last wrote it; action\?$")),
    ("exists", re.compile(r"^(?P<target>.+) already exists; action\?$")),
    ("apply", re.compile(r"^Apply (?P<target>.+)\?$")),
    ("remove", re.compile(r"^Remove (?P<target>.+)\?$")),
)
_CHEZMOI_CANONICAL_CHOICES: dict[str, tuple[tuple[str, ...], ...]] = {
    "changed": (("diff", "overwrite", "all-overwrite", "skip", "Skip-conflicts", "quit"),),
    "exists": (("diff", "overwrite", "all-overwrite", "skip", "Skip-conflicts", "quit"),),
    "apply": (
        ("diff", "yes", "no", "all", "quit"),
        ("yes", "no", "all", "quit"),
    ),
    "remove": (
        ("diff", "yes", "no", "all", "quit"),
        ("yes", "no", "all", "quit"),
    ),
}
_CHEZMOI_CHOICE_META: dict[str, tuple[str, str, str]] = {
    "diff": ("show local vs repo diff", "󰦓", "default"),
    "overwrite": ("overwrite with the repo version", "󰆓", "warn"),
    "all-overwrite": ("overwrite this and all remaining conflicts", "󰀦", "danger"),
    "skip": ("keep local file and continue", "󰒭", "default"),
    "Skip-conflicts": ("skip this and all remaining conflicts (Shift+S)", "󰒮", "default"),
    "quit": ("stop chezmoi apply", "󰗼", "muted"),
    "yes": ("apply this change", "󰄬", "default"),
    "no": ("do not apply this change", "󰜺", "muted"),
    "all": ("apply this and all remaining changes", "󰄭", "warn"),
    "merge": ("open merge tool", "󰃸", "default"),
}


@dataclass(frozen=True)
class ChezmoiQuestion:
    kind: str
    target: str
    raw_text: str


def _parse_chezmoi_question(raw_line: bytes) -> ChezmoiQuestion | None:
    text = strip_ansi(raw_line.decode("utf-8", errors="replace")).strip("\r\n")
    if not text:
        return None
    for kind, pattern in _CHEZMOI_QUESTION_RES:
        match = pattern.match(text)
        if match:
            target = match.group("target").strip()
            if target:
                return ChezmoiQuestion(kind=kind, target=target, raw_text=text)
    return None


def _parse_chezmoi_bubbletea_choices(raw: bytes, kind: str) -> list[str] | None:
    marker_idx = raw.find(b"\x1b[?2004h")
    if marker_idx != -1:
        tail = raw[marker_idx + len(b"\x1b[?2004h") :]
    else:
        marker_idx = raw.find(b"\x1b[?25l")
        if marker_idx == -1:
            return None
        tail = raw[marker_idx + len(b"\x1b[?25l") :]

    gt_idx = tail.find(b"> ")
    if gt_idx == -1:
        return None
    cr_idx = tail.find(b"\r", gt_idx + 2)
    if cr_idx == -1:
        return None
    frame = tail[gt_idx + 2 : cr_idx]
    has_erase = b"\x1b[K" in frame
    placeholder = strip_ansi(frame.decode("utf-8", errors="replace")).strip()
    if not placeholder:
        return None

    min_len = 8 if kind in ("changed", "exists") else 6
    for canonical in _CHEZMOI_CANONICAL_CHOICES.get(kind, ()):
        joined = "/".join(canonical)
        if len(placeholder) >= min_len and joined.startswith(placeholder):
            return list(canonical)
    if has_erase and _CHEZMOI_CHOICE_LINE_RE.fullmatch(placeholder):
        return placeholder.split("/")
    return None


def _chezmoi_choice_wire_bytes(choice: str, choices: Sequence[str]) -> bytes:
    """Return the shortest unique case-sensitive prefix matching chezmoibubbles' uniqueAbbreviations."""
    for length in range(1, len(choice) + 1):
        prefix = choice[:length]
        if sum(1 for item in choices if item.startswith(prefix)) == 1:
            return prefix.encode("utf-8")
    return choice.encode("utf-8") + b"\r"


def _assign_chezmoi_keys(choices: Sequence[str]) -> list[str]:
    used: set[str] = set()
    assigned: list[str] = []
    for choice in choices:
        candidate: str | None = None
        if choice:
            first = _fold_preserve_case(choice[0])
            if len(first) == 1 and first not in used:
                candidate = first
        if candidate is None:
            for ch in (*choice, *DEFAULT_FALLBACK_KEYS):
                norm = _fold_preserve_case(ch)
                if len(norm) == 1 and norm not in used and norm.lower() in DEFAULT_FALLBACK_KEYS:
                    candidate = norm
                    break
        if candidate is None:
            raise ValueError(f"No available shortcut keys for {choice!r}")
        used.add(candidate)
        assigned.append(candidate)
    return assigned


def _build_chezmoi_menu(
    question: ChezmoiQuestion,
    choices: Sequence[str],
) -> tuple[str, list[MenuItem], bool, str]:
    headers = {
        "changed": f"{question.target} · changed since last apply",
        "exists": f"{question.target} · already exists at destination",
        "apply": f"Apply {question.target}",
        "remove": f"Remove {question.target}",
    }
    header = headers.get(question.kind, f"{question.target} · action")
    keys = _assign_chezmoi_keys(choices)
    items: list[MenuItem] = []
    for key, choice in zip(keys, choices):
        desc, icon, tone = _CHEZMOI_CHOICE_META.get(choice, ("", "", "default"))
        items.append(MenuItem(key=key, value=choice, label=choice, description=desc, icon=icon, tone=tone))
    case_sensitive = len({fold_char(item.key) for item in items}) < len(items)
    arrows = _glyph("↑/↓", "up/down")
    sep = _glyph("·", "|")
    has_s_pair = "s" in keys and "S" in keys
    letter_hint = "press underlined key (S = Shift+S)" if has_s_pair else "press underlined key"
    hint = f"{arrows} move {sep} Enter confirm {sep} {letter_hint} {sep} Esc quit"
    return header, items, case_sensitive, hint


def _format_chezmoi_summary(question: ChezmoiQuestion, choice: str | None) -> str:
    sep = _glyph("·", "-")
    if choice in ("overwrite", "all-overwrite", "all"):
        mark = _style(_glyph("✓", "+"), STYLE_WARN)
        answer = _style(choice, STYLE_WARN)
    elif choice == "yes":
        mark = _style(_glyph("✓", "+"), STYLE_OK)
        answer = _style(choice, STYLE_OK)
    elif choice is None:
        mark = _style(_glyph("·", "-"), STYLE_MUTED)
        answer = _style("cancelled", STYLE_MUTED)
    else:
        mark = _style(_glyph("·", "-"), STYLE_MUTED)
        answer = _style(choice, STYLE_MUTED)
    return f" {mark} {question.target} {sep} {answer}\n"


def _write_all(fd: int, data: bytes) -> bool:
    view = memoryview(data)
    while view:
        try:
            written = os.write(fd, view)
        except InterruptedError:
            continue
        except OSError:
            return False
        if written <= 0:
            return False
        view = view[written:]
    return True


def _emit_passthrough(stdout_fd: int, data: bytes) -> None:
    if not data:
        return
    # Outer tty retains OPOST; collapse CRLF from inner PTY to avoid double CR.
    _write_all(stdout_fd, data.replace(b"\r\n", b"\n"))


def _copy_winsize(src_fd: int, dst_fd: int) -> None:
    try:
        packed = fcntl.ioctl(src_fd, termios.TIOCGWINSZ, struct.pack("HHHH", 0, 0, 0, 0))
        fcntl.ioctl(dst_fd, termios.TIOCSWINSZ, packed)
    except (OSError, ValueError):
        pass


def _flush_pty_slave_input(master_fd: int) -> None:
    """Discard unread input queued on the inner PTY slave (TCOFLUSH on master does not clear it on Linux)."""
    flush_fd = -1
    try:
        flush_fd = os.open(os.ptsname(master_fd), os.O_RDWR | os.O_NOCTTY)
        termios.tcflush(flush_fd, termios.TCIFLUSH)
    except (OSError, termios.error):
        pass
    finally:
        if flush_fd != -1:
            try:
                os.close(flush_fd)
            except OSError:
                pass


def _cc_byte(cc: Sequence[bytes | int], idx: int) -> int | None:
    if idx < 0 or idx >= len(cc):
        return None
    val = cc[idx]
    if isinstance(val, int):
        return val or None
    if isinstance(val, (bytes, bytearray)) and len(val) == 1:
        return val[0] or None
    return None


def _echo_repr_for_byte(byte: int, echoctl: bool) -> bytes:
    if byte == 0x09:
        return b"\t"
    if byte < 0x20 and echoctl:
        return b"^" + bytes([byte + 0x40])
    if byte == 0x7F and echoctl:
        return b"^?"
    return bytes([byte])


def _pop_utf8_entry(entries: list[tuple[int, bytes]]) -> list[tuple[int, bytes]]:
    if not entries:
        return []
    for size in range(1, min(4, len(entries)) + 1):
        candidate = bytes(entry[0] for entry in entries[-size:])
        try:
            if len(candidate.decode("utf-8")) == 1:
                popped = entries[-size:]
                del entries[-size:]
                return popped
        except UnicodeDecodeError:
            continue
    return [entries.pop()]


class _CanonicalInputBuffer:
    """Stage incomplete canonical-mode lines so type-ahead cannot leak into raw Bubbletea prompts.

    Lines already committed with Enter/EOF still forward to canonical prompts. When a child
    switches to raw mode (or disables ECHO, like sudo/getpass via TCSAFLUSH), staged input is
    discarded so stale single-key presses are not consumed as menu choices or passwords.
    """

    def __init__(self) -> None:
        self.entries: list[tuple[int, bytes]] = []
        self.echo_at_cursor = False
        self.pending_echo_suppress = bytearray()

    def note_stdout_emitted(self) -> None:
        self.echo_at_cursor = False

    def _erase_echoed(self, stdout_fd: int, echoed: bytes) -> None:
        if not echoed or not self.echo_at_cursor:
            return
        width = display_width(echoed.decode("utf-8", errors="replace"))
        if width > 0:
            _write_all(stdout_fd, b"\b \b" * width)

    def discard(self, stdout_fd: int) -> None:
        already_echoed = b"".join(echoed for _, echoed in self.entries)
        self.entries.clear()
        self._erase_echoed(stdout_fd, already_echoed)
        self.echo_at_cursor = False

    def strip_pending_echo(self, chunk: bytes) -> bytes:
        if not chunk or not self.pending_echo_suppress:
            return chunk
        pos = 0
        limit = min(len(chunk), len(self.pending_echo_suppress))
        while pos < limit and chunk[pos] == self.pending_echo_suppress[pos]:
            pos += 1
        if pos > 0:
            del self.pending_echo_suppress[:pos]
        if pos < len(chunk) and self.pending_echo_suppress:
            self.pending_echo_suppress.clear()
        return chunk[pos:]

    def feed(self, master_fd: int, stdout_fd: int, user_bytes: bytes) -> None:
        if not user_bytes:
            return
        try:
            slave_attrs = termios.tcgetattr(master_fd)
        except termios.error:
            self.discard(stdout_fd)
            _write_all(master_fd, user_bytes)
            return

        iflag = slave_attrs[0]
        lflag = slave_attrs[3]
        cc = slave_attrs[6]
        if not (lflag & termios.ICANON):
            self.discard(stdout_fd)
            _write_all(master_fd, user_bytes)
            return

        echo_on = bool(lflag & termios.ECHO)
        echoe_on = bool(lflag & termios.ECHOE)
        echok_on = bool(lflag & termios.ECHOK)
        echoctl_on = bool(lflag & termios.ECHOCTL)
        isig_on = bool(lflag & termios.ISIG)
        iexten_on = bool(lflag & termios.IEXTEN)
        noflsh_on = bool(lflag & termios.NOFLSH)
        icrnl_on = bool(iflag & termios.ICRNL)
        ixon_on = bool(iflag & termios.IXON)

        # Mirror TCSAFLUSH across ECHO mode transitions (e.g. sudo/getpass entry or exit) so
        # echoed type-ahead cannot poison a hidden prompt and partial hidden input cannot leak later.
        if any(bool(echoed) != echo_on for _, echoed in self.entries):
            self.discard(stdout_fd)

        vintr = _cc_byte(cc, termios.VINTR)
        vquit = _cc_byte(cc, termios.VQUIT)
        vsusp = _cc_byte(cc, termios.VSUSP)
        veof = _cc_byte(cc, termios.VEOF)
        veol = _cc_byte(cc, termios.VEOL)
        veol2 = _cc_byte(cc, termios.VEOL2)
        verase = _cc_byte(cc, termios.VERASE)
        vkill = _cc_byte(cc, termios.VKILL)
        vwerase = _cc_byte(cc, termios.VWERASE)
        vstart = _cc_byte(cc, termios.VSTART)
        vstop = _cc_byte(cc, termios.VSTOP)
        vlnext = _cc_byte(cc, termios.VLNEXT)
        vreprint = _cc_byte(cc, termios.VREPRINT)
        vdiscard = _cc_byte(cc, termios.VDISCARD)

        new_start = len(self.entries)
        pos = 0
        total = len(user_bytes)
        while pos < total:
            reply_match = _TERMINAL_REPLY_RE.match(user_bytes, pos)
            if reply_match is not None:
                _write_all(master_fd, reply_match.group(0))
                pos = reply_match.end()
                continue
            b = user_bytes[pos]
            pos += 1

            if isig_on and b in (vintr, vquit, vsusp):
                if not noflsh_on:
                    self.entries.clear()
                    self.pending_echo_suppress.clear()
                    self.echo_at_cursor = False
                    new_start = 0
                _write_all(master_fd, bytes([b]))
            elif ixon_on and b in (vstart, vstop):
                _write_all(master_fd, bytes([b]))
            elif b == 0x0A or (icrnl_on and b == 0x0D) or b in (veof, veol, veol2):
                raw_payload = bytes(entry[0] for entry in self.entries) + bytes([b])
                if echo_on:
                    for _, echoed in self.entries:
                        if not echoed:
                            break
                        self.pending_echo_suppress.extend(echoed)
                self.entries.clear()
                self.echo_at_cursor = False
                new_start = 0
                _write_all(master_fd, raw_payload)
            elif b == verase:
                popped = _pop_utf8_entry(self.entries)
                new_start = min(new_start, len(self.entries))
                if popped and echo_on and echoe_on:
                    self._erase_echoed(stdout_fd, b"".join(echoed for _, echoed in popped))
                if not self.entries:
                    self.echo_at_cursor = False
            elif b == vkill:
                erased = b"".join(echoed for _, echoed in self.entries)
                self.entries.clear()
                new_start = 0
                if echo_on and (echoe_on or echok_on):
                    self._erase_echoed(stdout_fd, erased)
                self.echo_at_cursor = False
            elif iexten_on and b == vwerase:
                popped = []
                while self.entries and self.entries[-1][0] in (0x20, 0x09):
                    popped.insert(0, self.entries.pop())
                while self.entries and self.entries[-1][0] not in (0x20, 0x09):
                    popped = _pop_utf8_entry(self.entries) + popped
                new_start = min(new_start, len(self.entries))
                if popped and echo_on and echoe_on:
                    self._erase_echoed(stdout_fd, b"".join(echoed for _, echoed in popped))
                if not self.entries:
                    self.echo_at_cursor = False
            elif iexten_on and b in (vlnext, vreprint, vdiscard):
                continue
            else:
                self.entries.append((b, b""))

        if echo_on and new_start < len(self.entries):
            echo_chunks: list[bytes] = []
            for idx in range(new_start, len(self.entries)):
                raw_byte, _ = self.entries[idx]
                echoed = _echo_repr_for_byte(raw_byte, echoctl_on)
                self.entries[idx] = (raw_byte, echoed)
                echo_chunks.append(echoed)
            combined = b"".join(echo_chunks)
            if combined:
                _write_all(stdout_fd, combined)
                self.echo_at_cursor = True


def run_chezmoi_apply(
    chezmoi_args: Sequence[str] = (),
    *,
    executable: str = "chezmoi",
) -> int:
    """Run `chezmoi apply` through a PTY proxy that renders conflict/action prompts via choose()."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        try:
            return subprocess.run([executable, "apply", *chezmoi_args], check=False).returncode
        except FileNotFoundError:
            sys.stderr.write(f"Executable not found: {executable}\n")
            sys.stderr.flush()
            return 127

    stdin_fd = sys.stdin.fileno()
    stdout_fd = sys.stdout.fileno()
    master_fd, slave_fd = pty.openpty()
    _copy_winsize(stdout_fd, slave_fd)

    def _setup_ctty() -> None:
        os.setsid()
        fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

    state = "PASSTHROUGH"
    line_buf = bytearray()
    line_flush_deadline: float | None = None
    prompt_buf = bytearray()
    held_raw_line = b""
    held_question: ChezmoiQuestion | None = None
    wait_deadline = 0.0
    prompt_forwarded_query = False
    prompt_shown_this_tick = False
    stdin_eof = False
    teardown_buf = bytearray()
    teardown_deadline = 0.0
    master_closed = False
    canon_input = _CanonicalInputBuffer()
    proc: subprocess.Popen[bytes] | None = None
    prev_winch: Any = None
    in_main_thread = threading.current_thread() is threading.main_thread()

    def _emit_out(data: bytes) -> None:
        if not data:
            return
        _emit_passthrough(stdout_fd, data)
        canon_input.note_stdout_emitted()

    def _handle_winch(_signum: int, _frame: Any) -> None:
        _copy_winsize(stdout_fd, master_fd)

    def _flush_prompt_fail_safe() -> None:
        nonlocal state, held_raw_line, held_question, prompt_forwarded_query
        if held_raw_line:
            _emit_out(held_raw_line)
        leftover = bytes(prompt_buf)
        prompt_buf.clear()
        held_raw_line = b""
        held_question = None
        prompt_forwarded_query = False
        state = "PASSTHROUGH"
        if leftover:
            _process_passthrough_chunk(leftover)

    def _handle_wait_prompt() -> None:
        nonlocal state, held_raw_line, held_question, wait_deadline
        nonlocal prompt_forwarded_query, prompt_shown_this_tick, stdin_eof
        nonlocal teardown_deadline, master_closed
        if held_question is None:
            state = "PASSTHROUGH"
            return
        while True:
            q_match = _TERMINAL_QUERY_RE.search(prompt_buf)
            if q_match is None:
                break
            _emit_out(bytes(prompt_buf[: q_match.end()]))
            del prompt_buf[: q_match.end()]
            prompt_forwarded_query = True

        choices = _parse_chezmoi_bubbletea_choices(bytes(prompt_buf), held_question.kind)
        if choices is not None:
            try:
                termios.tcflush(stdin_fd, termios.TCIFLUSH)
            except termios.error:
                pass
            header, items, case_sensitive, hint = _build_chezmoi_menu(held_question, choices)
            last_key = [""]
            child_advanced = False
            unexpected_child_data = bytearray()

            def _proxy_key_reader(_fd: int) -> str:
                nonlocal master_closed, stdin_eof, child_advanced
                while True:
                    if proc is not None and proc.poll() is not None:
                        master_closed = True
                        last_key[0] = "eof"
                        return "eof"
                    wait_fds = [master_fd]
                    if not stdin_eof:
                        wait_fds.append(stdin_fd)
                    try:
                        ready, _, _ = select.select(wait_fds, [], [], 0.1)
                    except InterruptedError:
                        continue
                    if master_fd in ready:
                        try:
                            drained = os.read(master_fd, 4096)
                        except OSError:
                            master_closed = True
                            last_key[0] = "eof"
                            return "eof"
                        if not drained:
                            master_closed = True
                            last_key[0] = "eof"
                            return "eof"
                        # Bail out if child moved past the Bubbletea prompt instead of only blinking its cursor.
                        if b"\n" in drained or b"\x1b[?25h" in drained:
                            unexpected_child_data.extend(drained)
                            child_advanced = True
                            last_key[0] = "eof"
                            return "eof"
                    if not stdin_eof and stdin_fd in ready:
                        key = read_key(stdin_fd, preserve_case=case_sensitive)
                        last_key[0] = key
                        if key == "eof":
                            stdin_eof = True
                        return key

            prompt_shown_this_tick = True
            sys.stdout.write("\033[?25l")
            sys.stdout.flush()
            selected = choose(
                items,
                header=header,
                hint=hint,
                case_sensitive=case_sensitive,
                stream=sys.stdout,
                key_reader=_proxy_key_reader,
            )
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
            try:
                termios.tcflush(stdin_fd, termios.TCIFLUSH)
            except termios.error:
                pass

            if master_closed:
                held_raw_line = b""
                held_question = None
                prompt_buf.clear()
                prompt_forwarded_query = False
                state = "PASSTHROUGH"
                return

            if child_advanced:
                held_raw_line = b""
                held_question = None
                prompt_buf.clear()
                prompt_forwarded_query = False
                teardown_buf.clear()
                teardown_deadline = time.monotonic() + 0.25
                state = "CONSUME_TEARDOWN"
                _handle_teardown_chunk(bytes(unexpected_child_data))
                return

            if selected is not None:
                send_bytes = _chezmoi_choice_wire_bytes(selected, choices)
                summary_choice: str | None = selected
            elif last_key[0] == "esc" and "quit" in choices:
                send_bytes = _chezmoi_choice_wire_bytes("quit", choices)
                summary_choice = "quit"
            else:
                send_bytes = b"\x03"
                summary_choice = None

            sys.stdout.write(_format_chezmoi_summary(held_question, summary_choice))
            sys.stdout.flush()
            _write_all(master_fd, send_bytes)
            held_raw_line = b""
            held_question = None
            prompt_buf.clear()
            prompt_forwarded_query = False
            teardown_buf.clear()
            teardown_deadline = time.monotonic() + 0.25
            state = "CONSUME_TEARDOWN"
            return

        if b"\n" in prompt_buf or time.monotonic() >= wait_deadline:
            _flush_prompt_fail_safe()

    def _process_passthrough_chunk(chunk: bytes) -> None:
        nonlocal state, line_flush_deadline, held_raw_line, held_question
        nonlocal wait_deadline, prompt_forwarded_query
        if chunk:
            line_buf.extend(chunk)
        line_flush_deadline = None
        while line_buf:
            nl_idx = line_buf.find(b"\n")
            q_match = _TERMINAL_QUERY_RE.search(line_buf)
            if q_match is not None and (nl_idx == -1 or q_match.start() < nl_idx):
                _emit_out(bytes(line_buf[: q_match.end()]))
                del line_buf[: q_match.end()]
                continue
            if nl_idx != -1:
                raw_line = bytes(line_buf[: nl_idx + 1])
                del line_buf[: nl_idx + 1]
                question = _parse_chezmoi_question(raw_line)
                if question is not None:
                    # Incomplete canonical input is staged in the proxy because chezmoi switches
                    # slave_fd to raw mode for Bubbletea within ~0.1ms of printing the question
                    # line, outracing post-hoc tcflush on the slave queue.
                    canon_input.discard(stdout_fd)
                    _flush_pty_slave_input(master_fd)
                    held_raw_line = raw_line
                    held_question = question
                    prompt_buf.clear()
                    prompt_buf.extend(line_buf)
                    line_buf.clear()
                    wait_deadline = time.monotonic() + 0.35
                    prompt_forwarded_query = False
                    state = "WAIT_PROMPT"
                    _handle_wait_prompt()
                    return
                _emit_out(raw_line)
                continue
            if len(line_buf) > 512:
                _emit_out(bytes(line_buf))
                line_buf.clear()
            else:
                line_flush_deadline = time.monotonic() + 0.02
            break

    def _handle_teardown_chunk(chunk: bytes) -> None:
        nonlocal state
        if chunk:
            teardown_buf.extend(chunk)
        show_idx = teardown_buf.find(b"\x1b[?25h")
        if show_idx != -1:
            pos = show_idx + len(b"\x1b[?25h")
            tail_m = _BUBBLETEA_TEARDOWN_TAIL_RE.match(teardown_buf, pos)
            if tail_m is not None:
                pos = tail_m.end()
            remainder = bytes(teardown_buf[pos:])
            teardown_buf.clear()
            state = "PASSTHROUGH"
            if remainder:
                _process_passthrough_chunk(remainder)
            return
        nl_idx = teardown_buf.find(b"\n")
        if nl_idx != -1:
            line_end = nl_idx - 1 if nl_idx > 0 and teardown_buf[nl_idx - 1 : nl_idx] == b"\r" else nl_idx
            cr_idx = teardown_buf.rfind(b"\r", 0, line_end)
            remainder = bytes(teardown_buf[cr_idx + 1 :]) if cr_idx != -1 else bytes(teardown_buf)
            teardown_buf.clear()
            state = "PASSTHROUGH"
            if remainder:
                _process_passthrough_chunk(remainder)
            return
        if time.monotonic() >= teardown_deadline:
            stripped = strip_ansi(teardown_buf.decode("utf-8", errors="replace")).replace("\r", "").strip()
            raw_leftover = bytes(teardown_buf)
            teardown_buf.clear()
            state = "PASSTHROUGH"
            if stripped and not re.fullmatch(r">\s*\S{0,32}", stripped):
                _process_passthrough_chunk(raw_leftover)

    def _dispatch_master_chunk(chunk: bytes) -> None:
        chunk = canon_input.strip_pending_echo(chunk)
        if not chunk:
            return
        if state == "PASSTHROUGH":
            _process_passthrough_chunk(chunk)
        elif state == "WAIT_PROMPT":
            prompt_buf.extend(chunk)
            _handle_wait_prompt()
        elif state == "CONSUME_TEARDOWN":
            _handle_teardown_chunk(chunk)

    try:
        # Enter raw mode before spawning chezmoi so TCSAFLUSH never drops OSC/DSR replies.
        with raw_terminal(stdin_fd, sys.stdout, hide_cursor=False, raw_input=True):
            if in_main_thread:
                prev_winch = signal.getsignal(signal.SIGWINCH)
                signal.signal(signal.SIGWINCH, _handle_winch)
            try:
                proc = subprocess.Popen(
                    [executable, "apply", *chezmoi_args],
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    preexec_fn=_setup_ctty,
                    close_fds=True,
                )
            except FileNotFoundError:
                sys.stderr.write(f"Executable not found: {executable}\n")
                sys.stderr.flush()
                return 127
            os.close(slave_fd)
            slave_fd = -1

            while not master_closed:
                prompt_shown_this_tick = False
                now = time.monotonic()
                timeout: float | None = None
                if state == "PASSTHROUGH" and line_flush_deadline is not None:
                    timeout = max(0.0, line_flush_deadline - now)
                elif state == "WAIT_PROMPT":
                    timeout = max(0.0, wait_deadline - now)
                elif state == "CONSUME_TEARDOWN":
                    timeout = max(0.0, teardown_deadline - now)
                timeout = 0.1 if timeout is None else min(timeout, 0.1)

                read_fds = [master_fd]
                can_read_stdin = not stdin_eof and (
                    state == "PASSTHROUGH" or (state == "WAIT_PROMPT" and prompt_forwarded_query)
                )
                if can_read_stdin:
                    read_fds.append(stdin_fd)

                try:
                    ready, _, _ = select.select(read_fds, [], [], timeout)
                except InterruptedError:
                    continue

                if master_fd in ready:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        chunk = b""
                    if not chunk:
                        master_closed = True
                        break
                    _dispatch_master_chunk(chunk)

                if (
                    not master_closed
                    and not stdin_eof
                    and not prompt_shown_this_tick
                    and stdin_fd in ready
                    and (state == "PASSTHROUGH" or (state == "WAIT_PROMPT" and prompt_forwarded_query))
                ):
                    if select.select([stdin_fd], [], [], 0)[0]:
                        try:
                            user_bytes = os.read(stdin_fd, 1024)
                        except OSError:
                            user_bytes = b""
                        if not user_bytes:
                            stdin_eof = True
                        elif state == "PASSTHROUGH":
                            canon_input.feed(master_fd, stdout_fd, user_bytes)
                        else:
                            _write_all(master_fd, user_bytes)

                now = time.monotonic()
                if state == "PASSTHROUGH" and line_buf and line_flush_deadline is not None and now >= line_flush_deadline:
                    _emit_out(bytes(line_buf))
                    line_buf.clear()
                    line_flush_deadline = None
                elif state == "WAIT_PROMPT" and now >= wait_deadline:
                    _flush_prompt_fail_safe()
                elif state == "CONSUME_TEARDOWN" and now >= teardown_deadline:
                    _handle_teardown_chunk(b"")

                if not master_closed and proc.poll() is not None:
                    # Drain until idle (bounded by bytes, not wall clock) so slow outer terminals keep tail output.
                    max_drain_bytes = 4 * 1024 * 1024
                    drained_bytes = 0
                    while drained_bytes < max_drain_bytes:
                        try:
                            drain_ready, _, _ = select.select([master_fd], [], [], 0.05)
                        except InterruptedError:
                            continue
                        if not drain_ready:
                            break
                        try:
                            tail_chunk = os.read(master_fd, 4096)
                        except OSError:
                            break
                        if not tail_chunk:
                            break
                        drained_bytes += len(tail_chunk)
                        _dispatch_master_chunk(tail_chunk)
                    master_closed = True
                    break

            if state == "PASSTHROUGH" and line_buf:
                _emit_out(bytes(line_buf))
                line_buf.clear()
            elif state == "WAIT_PROMPT":
                if held_raw_line:
                    _emit_out(held_raw_line)
                if prompt_buf:
                    _emit_out(bytes(prompt_buf))
                held_raw_line = b""
                prompt_buf.clear()
            elif state == "CONSUME_TEARDOWN" and teardown_buf:
                stripped = strip_ansi(teardown_buf.decode("utf-8", errors="replace")).replace("\r", "").strip()
                if stripped and not re.fullmatch(r">\s*\S{0,32}", stripped):
                    _emit_out(bytes(teardown_buf))
                teardown_buf.clear()
    finally:
        if in_main_thread and prev_winch is not None:
            signal.signal(signal.SIGWINCH, prev_winch)
        if slave_fd != -1:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        try:
            os.close(master_fd)
        except OSError:
            pass
        if proc is not None:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    proc.wait(timeout=1.0)

    if proc is None:
        return 1
    return 128 + abs(proc.returncode) if proc.returncode < 0 else proc.returncode


def _shorten_path(path: Path) -> str:
    home = Path.home()
    try:
        rel = path.resolve().relative_to(home.resolve())
        return f"~/{rel}"
    except ValueError:
        return str(path)


def _read_host_toml() -> tuple[bool, list[str], list[str]]:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    host_file = config_home / "dotfiles" / "host.toml"
    if not host_file.is_file():
        return False, [], []
    try:
        data = tomllib.loads(host_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False, [], []
    if not isinstance(data, dict):
        return False, [], []
    bundles_raw = data.get("bundles", [])
    bundles = [item for item in bundles_raw if isinstance(item, str)] if isinstance(bundles_raw, list) else []
    input_section = data.get("input", {})
    layouts_raw = input_section.get("keyboard_layouts", []) if isinstance(input_section, dict) else []
    layouts = [item for item in layouts_raw if isinstance(item, str)] if isinstance(layouts_raw, list) else []
    return True, bundles, layouts


def collect_status(repo: Path, ai_clients: str) -> dict[str, object]:
    """Gather lightweight live repository, Chezmoi, host, and AI status."""
    branch = ""
    dirty_count = 0
    if (repo / ".git").exists() and shutil.which("git"):
        try:
            branch_res = subprocess.run(
                ["git", "-C", str(repo), "branch", "--show-current"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
            branch = branch_res.stdout.strip() or "detached"
            status_res = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
            if status_res.returncode == 0:
                dirty_count = sum(1 for line in status_res.stdout.splitlines() if line.strip())
        except (OSError, subprocess.TimeoutExpired):
            branch = ""

    chezmoi_pending: int | None = None
    if shutil.which("chezmoi"):
        try:
            cz = subprocess.run(
                ["chezmoi", "status", "--exclude=scripts"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
            if cz.returncode == 0:
                chezmoi_pending = sum(1 for line in cz.stdout.splitlines() if line.strip())
        except (OSError, subprocess.TimeoutExpired):
            chezmoi_pending = None

    configured, bundles, layouts = _read_host_toml()
    return {
        "repo": str(repo),
        "repo_display": _shorten_path(repo),
        "branch": branch or "n/a",
        "dirty_count": dirty_count,
        "chezmoi_pending": chezmoi_pending,
        "configured": configured,
        "bundles": bundles,
        "keyboard_layouts": layouts,
        "ai_clients": ai_clients or "none",
    }


def _plain_box(text: str, width: int | None = None) -> str:
    raw_lines = text.splitlines() or [""]
    inner_w = max((display_width(line) for line in raw_lines), default=0)
    if width is not None:
        inner_w = max(inner_w, width - 6)
    if ascii_mode():
        tl, tr, bl, br, h, v = "+", "+", "+", "+", "-", "|"
    else:
        tl, tr, bl, br, h, v = "╭", "╮", "╰", "╯", "─", "│"
    border_top = _style(f"{tl}{h * (inner_w + 4)}{tr}", STYLE_RULE)
    border_bot = _style(f"{bl}{h * (inner_w + 4)}{br}", STYLE_RULE)
    rows = [border_top]
    for line in raw_lines:
        pad = " " * max(0, inner_w - display_width(line))
        left = _style(v, STYLE_RULE)
        right = _style(v, STYLE_RULE)
        rows.append(f"{left}  {line}{pad}  {right}")
    rows.append(border_bot)
    return "\n".join(rows)


def _box(text: str, padding: str = "0 2", width: int = 0) -> str:
    if _gum_available() and color_enabled() and not ascii_mode():
        cmd = [
            "gum",
            "style",
            "--border",
            "rounded",
            "--border-foreground",
            "4",
            "--padding",
            padding,
            "--no-strip-ansi",
        ]
        if width > 0:
            cmd.extend(["--width", str(width)])
        cmd.append(text)
        res = subprocess.run(
            cmd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_gum_env(),
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.rstrip("\n")
    return _plain_box(text, width=width or None)


def _gum_join_horizontal(left: str, right: str) -> str | None:
    if not _gum_available() or not color_enabled() or ascii_mode():
        return None
    res = subprocess.run(
        ["gum", "join", "--horizontal", left, "  ", right],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_gum_env(),
        check=False,
    )
    if res.returncode != 0:
        return None
    return res.stdout.rstrip("\n")


def _format_bundles_summary(bundles: Sequence[str], max_width: int) -> str:
    joined = ", ".join(bundles)
    if display_width(joined) <= max_width:
        return joined
    kept: list[str] = []
    for idx, name in enumerate(bundles):
        remaining = len(bundles) - (idx + 1)
        suffix = f", +{remaining}" if remaining > 0 else ""
        candidate = ", ".join((*kept, name)) + suffix
        if display_width(candidate) <= max_width:
            kept.append(name)
        else:
            break
    if kept:
        remaining = len(bundles) - len(kept)
        return ", ".join(kept) + (f", +{remaining}" if remaining > 0 else "")
    return truncate_display(joined, max_width)


def _middle_truncate(text: str, max_width: int) -> str:
    if display_width(text) <= max_width:
        return text
    ellipsis = "..." if ascii_mode() else "…"
    ew = display_width(ellipsis)
    if max_width <= ew + 2:
        return truncate_display(text, max_width)
    head = (max_width - ew) // 2
    tail = max_width - ew - head
    return f"{text[:head]}{ellipsis}{text[-tail:]}"


def render_dashboard(status: dict[str, object], width: int | None = None) -> str:
    """Render the live dotf header dashboard using gum style/join when available."""
    cols = width if width is not None else _terminal_width()
    dual_pane = cols >= 78 and _gum_available() and color_enabled() and not ascii_mode()
    if dual_pane:
        left_target_w = max(30, min(36, cols // 3))
        right_target_w = max(42, cols - left_target_w - 4)
        # gum style --border rounded --padding "0 2" reserves 2 border + 4 padding columns.
        left_inner = max(18, left_target_w - 6)
        right_inner = max(28, right_target_w - 6)
    else:
        left_target_w = 0
        right_target_w = 0
        left_inner = max(12, cols - 6)
        right_inner = max(12, cols - 6)

    brand_icon = _glyph("󰣇 ", "")
    brand_line = _style(truncate_display(f"{brand_icon}dotf", left_inner), "\033[1;36m")
    raw_subtitle = "Chezmoi · Hyprland · AI" if not ascii_mode() else "Chezmoi | Hyprland | AI"
    subtitle = _style(truncate_display(raw_subtitle, left_inner), STYLE_MUTED)
    repo_line = _middle_truncate(str(status.get("repo_display", "")), left_inner)
    left_body = "\n".join([brand_line, subtitle, "", _style(repo_line, FG_WHITE)])

    compact_labels = right_inner < 30
    if compact_labels:
        # Reserve "▸ " (2) + 4-char label + " " (1) = 7 columns before the value.
        val_max_w = max(8, right_inner - 7)
        branch_label = f"{_style('Br', STYLE_MUTED)}  "
        cz_label = f"{_style('Cz', STYLE_MUTED)}  "
        bundles_label = f"{_style('Bndl', STYLE_MUTED)}"
        ai_label = f"{_style('AI', STYLE_MUTED)}  "
    else:
        # Reserve "▸ " (2) + 8-char label + "  " (2) = 12 columns before the value.
        val_max_w = max(14, right_inner - 12)
        branch_label = f"{_style('Branch', STYLE_MUTED)}  "
        cz_label = f"{_style('Chezmoi', STYLE_MUTED)} "
        bundles_label = f"{_style('Bundles', STYLE_MUTED)} "
        ai_label = f"{_style('AI', STYLE_MUTED)}      "
    sep = _style(_glyph("▸", ">"), STYLE_CURSOR)

    branch = str(status.get("branch", "n/a"))
    dirty_count = int(status.get("dirty_count", 0))  # type: ignore[arg-type]
    git_plain = "clean" if dirty_count == 0 else ("1 change" if dirty_count == 1 else f"{dirty_count} changes")
    warn_plain = " (not main)" if branch not in ("main", "n/a") else ""
    mid = _glyph("·", "|")
    branch_tail_w = display_width(f" {mid} {git_plain}{warn_plain}")
    if warn_plain and val_max_w - branch_tail_w < 10:
        warn_plain = " (!main)"
        branch_tail_w = display_width(f" {mid} {git_plain}{warn_plain}")
    if val_max_w - branch_tail_w < 4:
        git_plain = "ok" if dirty_count == 0 else f"{dirty_count}c"
        branch_tail_w = display_width(f" {mid} {git_plain}{warn_plain}")
    if val_max_w - branch_tail_w < 4 and warn_plain:
        warn_plain = "!"
        branch_tail_w = display_width(f" {mid} {git_plain}{warn_plain}")
    branch_budget = val_max_w - branch_tail_w
    if branch_budget >= 3:
        branch_shown = _middle_truncate(branch, branch_budget)
        git_state = _style(git_plain, STYLE_OK if dirty_count == 0 else STYLE_WARN)
        branch_warn = f" {_style(warn_plain.lstrip(), STYLE_WARN)}" if warn_plain else ""
        branch_val = f"{_style(branch_shown, BOLD)} {mid} {git_state}{branch_warn}"
    else:
        branch_val = _style(truncate_display(f"{branch} {mid} {git_plain}", val_max_w), BOLD)

    pending = status.get("chezmoi_pending")
    if pending is None:
        cz_val = _style("n/a", STYLE_MUTED)
    elif pending == 0:
        cz_val = _style("up to date", STYLE_OK)
    else:
        cz_text = truncate_display(f"{pending} pending", val_max_w)
        cz_val = _style(cz_text, STYLE_WARN)

    bundles = [str(b) for b in status.get("bundles", [])]  # type: ignore[arg-type]
    if bundles:
        bundles_val = _format_bundles_summary(bundles, val_max_w)
    elif status.get("configured"):
        bundles_val = _style("base", STYLE_MUTED)
    else:
        bundles_val = _style(truncate_display("no host.toml", val_max_w), STYLE_WARN)

    ai_val = truncate_display(str(status.get("ai_clients", "none")), val_max_w)
    right_lines = [
        f"{sep} {branch_label} {branch_val}",
        f"{sep} {cz_label} {cz_val}",
        f"{sep} {bundles_label} {bundles_val}",
        f"{sep} {ai_label} {ai_val}",
    ]
    right_body = "\n".join(right_lines)

    if dual_pane:
        left_box = _box(left_body, padding="0 2", width=left_target_w)
        right_box = _box(right_body, padding="0 2", width=right_target_w)
        joined = _gum_join_horizontal(left_box, right_box)
        if joined:
            return joined

    combined = "\n".join([left_body, "", right_body])
    return _box(combined, padding="0 2")


def render_section(title: str, subtitle: str = "", width: int | None = None) -> str:
    cols = width if width is not None else _terminal_width()
    inner_max = max(12, cols - 6)
    body = _style(truncate_display(title, inner_max), STYLE_HEADER)
    if subtitle:
        body = f"{body}\n{_style(truncate_display(subtitle, inner_max), STYLE_MUTED)}"
    return _box(body, padding="0 2")


def render_step(index: int, total: int, title: str, detail: str = "", width: int | None = None) -> str:
    cols = width if width is not None else _terminal_width()
    inner_max = max(12, cols - 6)
    prefix = f"Step {index}/{total}"
    sep = _glyph("·", "-")
    badge = _style(prefix, "\033[1;36m")
    title_budget = max(4, inner_max - display_width(f"{prefix} {sep} "))
    text = f"{badge} {sep} {_style(truncate_display(title, title_budget), BOLD)}"
    if detail:
        text = f"{text}\n{_style(truncate_display(detail, inner_max), STYLE_MUTED)}"
    return _box(text, padding="0 2")


def render_summary_card(title: str, rows: Sequence[tuple[str, str]], width: int | None = None) -> str:
    cols = width if width is not None else _terminal_width()
    inner_max = max(12, cols - 6)
    key_w = max((display_width(label) for label, _ in rows), default=8)
    key_w = min(key_w, max(6, inner_max // 3))
    lines = [_style(truncate_display(title, inner_max), STYLE_OK)]
    sep = _style(_glyph("▸", ">"), STYLE_CURSOR)
    val_max = max(4, inner_max - 2 - key_w - 2)
    for label, value in rows:
        shown_label = truncate_display(label, key_w)
        pad = " " * max(0, key_w - display_width(shown_label))
        shown_val = truncate_display(value, val_max)
        lines.append(f"{sep} {_style(shown_label, STYLE_MUTED)}{pad}  {shown_val}")
    return _box("\n".join(lines), padding="0 2")


def format_diff_text(text: str) -> str:
    """Colorize unified diff lines with ANSI 0-15 codes safe for gum pager."""
    if not color_enabled():
        return text
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file ", "deleted file ")):
            out.append(f"\033[1;34m{line}{RESET}")
        elif line.startswith("@@"):
            out.append(f"{FG_CYAN}{line}{RESET}")
        elif line.startswith("+"):
            out.append(f"{FG_GREEN}{line}{RESET}")
        elif line.startswith("-"):
            out.append(f"{FG_RED}{line}{RESET}")
        else:
            out.append(line)
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(out) + suffix


def format_doctor_text(text: str) -> str:
    """Colorize doctor.sh status prefixes with ANSI 0-15 codes."""
    if not color_enabled():
        return text
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith("✓ "):
            out.append(f"{FG_GREEN}✓{RESET}{line[1:]}")
        elif line.startswith("! "):
            out.append(f"\033[1;33m!{RESET}{line[1:]}")
        elif line.startswith("✗ "):
            out.append(f"\033[1;31m✗{RESET}{line[1:]}")
        elif line.startswith("· "):
            out.append(f"{STYLE_MUTED}{line}{RESET}")
        else:
            out.append(line)
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(out) + suffix


def _collect_package_rows(repo: Path) -> list[tuple[str, str, str, str]]:
    _, bundles, _ = _read_host_toml()
    active_scopes = {"base"} | {f"bundle:{bundle}" for bundle in bundles}
    rows: list[tuple[str, str, str, str]] = []
    packages_csv = repo / "packages.csv"
    if packages_csv.is_file():
        with packages_csv.open(encoding="utf-8", newline="") as fh:
            for row in csv.reader(fh):
                if len(row) < 4:
                    continue
                scope, category, package, source = (cell.strip() for cell in row[:4])
                if scope in active_scopes:
                    rows.append((scope, category, package, source))
    flatpaks_csv = repo / "flatpaks.csv"
    if flatpaks_csv.is_file():
        with flatpaks_csv.open(encoding="utf-8", newline="") as fh:
            for row in csv.reader(fh):
                if len(row) < 5:
                    continue
                scope, category, app_id, remote = (cell.strip() for cell in row[:4])
                if scope in active_scopes:
                    rows.append((scope, category, app_id, f"flatpak:{remote}"))
    rows.sort(key=lambda item: (item[0] != "base", item[0], item[1], item[2]))
    return rows


def render_packages_table(repo: Path) -> str:
    """Render active base/bundle packages and Flatpaks as a rounded table."""
    rows = _collect_package_rows(repo)
    headers = ("Scope", "Category", "Package", "Source")
    if not rows:
        return "No packages for active scopes."

    widths = [
        min(28, max(display_width(headers[i]), *(display_width(r[i]) for r in rows)))
        for i in range(4)
    ]
    if _gum_available() and color_enabled() and not ascii_mode():
        csv_lines = [",".join(headers)]
        for row in rows:
            csv_lines.append(",".join(row))
        res = subprocess.run(
            [
                "gum",
                "table",
                "--print",
                "--border",
                "rounded",
                "--border.foreground",
                "4",
                "--header.foreground",
                "6",
                "--widths",
                ",".join(str(w) for w in widths),
            ],
            input="\n".join(csv_lines) + "\n",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_gum_env(),
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.rstrip("\n")

    header_line = "  ".join(headers[i].ljust(widths[i]) for i in range(4))
    rule_line = "  ".join("-" * widths[i] for i in range(4))
    body_lines = [
        "  ".join(truncate_display(row[i], widths[i]).ljust(widths[i]) for i in range(4))
        for row in rows
    ]
    return "\n".join([header_line, rule_line, *body_lines])


def _parse_item_spec(spec: str) -> MenuItem:
    parts = spec.split("|")
    if len(parts) < 3:
        raise ValueError(f"Invalid spec (expected key|value|label[|desc|icon|tone]): {spec!r}")
    parts.extend([""] * (6 - len(parts)))
    key, value, label, desc, icon, tone = (part.strip() for part in parts[:6])
    return MenuItem(
        key=key,
        value=value,
        label=label,
        description=desc,
        icon=icon,
        tone=tone or "default",
    )


def _build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="dotf_tui.py")
    sub = root.add_subparsers(dest="command", required=True)

    p_choose = sub.add_parser("choose")
    p_choose.add_argument("--header", default="")
    p_choose.add_argument("--hint", default="")
    p_choose.add_argument("--back", action="store_true")
    p_choose.add_argument("--item", action="append", required=True)

    p_confirm = sub.add_parser("confirm")
    p_confirm.add_argument("prompt")
    p_confirm.add_argument("--default", action="store_true")
    p_confirm.add_argument("--affirmative", default="Yes")
    p_confirm.add_argument("--negative", default="No")

    p_dash = sub.add_parser("dashboard")
    p_dash.add_argument("--repo", required=True)
    p_dash.add_argument("--ai-clients", default="")

    p_section = sub.add_parser("section")
    p_section.add_argument("title")
    p_section.add_argument("--subtitle", default="")

    p_pause = sub.add_parser("pause")
    p_pause.add_argument("--message", default="Press any key to return to the menu...")

    sub.add_parser("format-diff")
    sub.add_parser("format-doctor")

    p_pkg = sub.add_parser("packages-table")
    p_pkg.add_argument("--repo", required=True)

    p_cz = sub.add_parser("chezmoi-apply")
    p_cz.add_argument("chezmoi_args", nargs=argparse.REMAINDER)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "choose":
        items = [_parse_item_spec(spec) for spec in args.item]
        selected = choose(items, header=args.header, hint=args.hint, allow_back_keys=args.back)
        if selected is None:
            return 130
        print(selected)
        return 0
    if args.command == "confirm":
        result = confirm(
            args.prompt,
            default=args.default,
            affirmative=args.affirmative,
            negative=args.negative,
        )
        if result is None:
            return 130
        return 0 if result else 1
    if args.command == "dashboard":
        status = collect_status(Path(args.repo), args.ai_clients)
        print(render_dashboard(status))
        return 0
    if args.command == "section":
        print(render_section(args.title, args.subtitle))
        return 0
    if args.command == "pause":
        pause(args.message)
        return 0
    if args.command == "format-diff":
        raw = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape")
        sys.stdout.buffer.write(format_diff_text(raw).encode("utf-8", errors="surrogateescape"))
        sys.stdout.buffer.flush()
        return 0
    if args.command == "format-doctor":
        raw = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape")
        sys.stdout.buffer.write(format_doctor_text(raw).encode("utf-8", errors="surrogateescape"))
        sys.stdout.buffer.flush()
        return 0
    if args.command == "packages-table":
        print(render_packages_table(Path(args.repo)))
        return 0
    if args.command == "chezmoi-apply":
        cz_args = list(args.chezmoi_args)
        if cz_args and cz_args[0] == "--":
            cz_args = cz_args[1:]
        return run_chezmoi_apply(cz_args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
