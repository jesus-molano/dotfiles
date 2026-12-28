#!/usr/bin/env python3
"""Shared ANSI 0-15 TUI widgets, mnemonic highlighting, and dashboard views for dotf."""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import termios
import threading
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


def fold_char(ch: str) -> str:
    decomposed = unicodedata.normalize("NFD", ch)
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return stripped.casefold()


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
            raise ValueError(f"Sin teclas disponibles para {value!r}")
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
def raw_terminal(fd: int, out: TextIO) -> Iterator[None]:
    """Disable echo/canonical/signals while keeping OPOST and restoring terminal state on exit or signal."""
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    new[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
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
            if out.isatty():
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


def read_key(fd: int) -> str:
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
        return "eof"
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
        return fold_char(decoded) if decoded else "unknown"
    if 0x20 <= lead <= 0x7E:
        return first.decode("ascii").lower()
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


def _validate_unique_keys(items: Sequence[MenuItem]) -> dict[str, int]:
    key_map: dict[str, int] = {}
    for idx, item in enumerate(items):
        norm = fold_char(item.key)
        if len(norm) != 1:
            raise ValueError(f"Tecla inválida para {item.label!r}: {item.key!r}")
        if norm in key_map:
            raise ValueError(f"Tecla duplicada {item.key!r} en {item.label!r}")
        key_map[norm] = idx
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
        esc_label = "Esc volver" if allow_back_keys else "Esc salir"
        arrows = _glyph("↑/↓", "up/down")
        sep = _glyph("·", "|")
        hint = f"{arrows} mover {sep} Enter abrir {sep} pulsa la letra subrayada {sep} {esc_label}"
    lines.append(_format_hint(hint, cols))
    return lines


def choose(
    items: Sequence[MenuItem],
    header: str = "",
    hint: str = "",
    allow_back_keys: bool = False,
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> str | None:
    """Interactive single-key + arrow menu returning the selected value or None on cancel."""
    if not items:
        return None
    key_map = _validate_unique_keys(items)
    out = stream if stream is not None else sys.stderr
    index = 0
    fd = sys.stdin.fileno() if key_reader is None else -1
    reader = key_reader if key_reader is not None else read_key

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
            key = fold_char(raw_key) if len(raw_key) == 1 else raw_key
            if key in key_map:
                _clear_lines(out, prev_lines)
                return items[key_map[key]].value
            if key == "enter":
                _clear_lines(out, prev_lines)
                return items[index].value
            if key in ("esc", "ctrl_c", "eof") or (allow_back_keys and key == "backspace"):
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
    yes_btn = _confirm_button("s", affirmative, selected, True)
    no_btn = _confirm_button("n", negative, not selected, False)
    sep = _glyph("·", "|")
    arrows = _glyph("←/→", "left/right")
    hint = f"pulsa S o N {sep} {arrows} cambiar {sep} Enter confirmar {sep} Esc cancelar"
    return [
        f" {_style('?', STYLE_CURSOR)} {_style(title, BOLD)}",
        f"   {yes_btn}   {no_btn}",
        _format_hint(hint, cols),
    ]


def confirm(
    prompt: str,
    default: bool = False,
    affirmative: str = "Sí",
    negative: str = "No",
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> bool | None:
    """Interactive yes/no confirmation supporting s/y/n hotkeys and arrow toggling."""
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
            answer = _style("cancelado", STYLE_MUTED)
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
            if key in ("s", "y"):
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
            if key in ("esc", "ctrl_c", "eof"):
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
        noun = "activo" if count == 1 else "activos"
        hint = (
            f"{arrows} mover {sep} letra/Espacio marcar {sep} "
            f"Enter confirmar ({count} {noun}) {sep} Esc cancelar"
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
            if key in ("esc", "ctrl_c", "eof"):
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
    message: str = "Pulsa cualquier tecla para volver al menú...",
    stream: TextIO | None = None,
    key_reader: Callable[[int], str] | None = None,
) -> None:
    out = stream if stream is not None else sys.stderr
    out.write(f"\n {_style(message, STYLE_MUTED)}")
    out.flush()
    if key_reader is not None:
        key_reader(-1)
        out.write("\n")
        out.flush()
        return
    if sys.stdin.isatty():
        fd = sys.stdin.fileno()
        with raw_terminal(fd, out):
            read_key(fd)
        out.write("\r\033[2K")
        out.flush()
        return
    try:
        input()
    except EOFError:
        pass
    out.write("\n")
    out.flush()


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
        "branch": branch or "n/d",
        "dirty_count": dirty_count,
        "chezmoi_pending": chezmoi_pending,
        "configured": configured,
        "bundles": bundles,
        "keyboard_layouts": layouts,
        "ai_clients": ai_clients or "ninguno",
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
    raw_subtitle = "Chezmoi · Hyprland · IA" if not ascii_mode() else "Chezmoi | Hyprland | IA"
    subtitle = _style(truncate_display(raw_subtitle, left_inner), STYLE_MUTED)
    repo_line = _middle_truncate(str(status.get("repo_display", "")), left_inner)
    left_body = "\n".join([brand_line, subtitle, "", _style(repo_line, FG_WHITE)])

    compact_labels = right_inner < 30
    if compact_labels:
        # Reserve "▸ " (2) + 4-char label + " " (1) = 7 columns before the value.
        val_max_w = max(8, right_inner - 7)
        branch_label = f"{_style('Rama', STYLE_MUTED)}"
        cz_label = f"{_style('Cz', STYLE_MUTED)}  "
        bundles_label = f"{_style('Bndl', STYLE_MUTED)}"
        ai_label = f"{_style('IA', STYLE_MUTED)}  "
    else:
        # Reserve "▸ " (2) + 8-char label + "  " (2) = 12 columns before the value.
        val_max_w = max(14, right_inner - 12)
        branch_label = f"{_style('Rama', STYLE_MUTED)}    "
        cz_label = f"{_style('Chezmoi', STYLE_MUTED)} "
        bundles_label = f"{_style('Bundles', STYLE_MUTED)} "
        ai_label = f"{_style('IA', STYLE_MUTED)}      "
    sep = _style(_glyph("▸", ">"), STYLE_CURSOR)

    branch = str(status.get("branch", "n/d"))
    dirty_count = int(status.get("dirty_count", 0))  # type: ignore[arg-type]
    git_plain = "limpio" if dirty_count == 0 else f"{dirty_count} cambios"
    warn_plain = " (no main)" if branch not in ("main", "n/d") else ""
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
        cz_val = _style("n/d", STYLE_MUTED)
    elif pending == 0:
        cz_val = _style("al día", STYLE_OK)
    else:
        noun = "pendiente" if pending == 1 else "pendientes"
        cz_text = truncate_display(f"{pending} {noun}", val_max_w)
        cz_val = _style(cz_text, STYLE_WARN)

    bundles = [str(b) for b in status.get("bundles", [])]  # type: ignore[arg-type]
    if bundles:
        bundles_val = _format_bundles_summary(bundles, val_max_w)
    elif status.get("configured"):
        bundles_val = _style("base", STYLE_MUTED)
    else:
        bundles_val = _style(truncate_display("sin host.toml", val_max_w), STYLE_WARN)

    ai_val = truncate_display(str(status.get("ai_clients", "ninguno")), val_max_w)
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
    prefix = f"Paso {index}/{total}"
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
    headers = ("Ámbito", "Categoría", "Paquete", "Origen")
    if not rows:
        return "No hay paquetes para los ámbitos activos."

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
        raise ValueError(f"Spec inválida (se espera key|value|label[|desc|icon|tone]): {spec!r}")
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
    p_confirm.add_argument("--affirmative", default="Sí")
    p_confirm.add_argument("--negative", default="No")

    p_dash = sub.add_parser("dashboard")
    p_dash.add_argument("--repo", required=True)
    p_dash.add_argument("--ai-clients", default="")

    p_section = sub.add_parser("section")
    p_section.add_argument("title")
    p_section.add_argument("--subtitle", default="")

    p_pause = sub.add_parser("pause")
    p_pause.add_argument("--message", default="Pulsa cualquier tecla para volver al menú...")

    sub.add_parser("format-diff")
    sub.add_parser("format-doctor")

    p_pkg = sub.add_parser("packages-table")
    p_pkg.add_argument("--repo", required=True)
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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
