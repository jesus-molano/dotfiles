#!/usr/bin/env python3
"""Generate art-directed 2560x1440 wallpapers for the custom Noctalia themes."""

from __future__ import annotations

import math
from pathlib import Path

import cairo
import numpy as np
from PIL import Image

W, H = 2560, 1440
OUT_ROOT = (
    Path(__file__).resolve().parents[1]
    / "noctalia/.local/share/wallpapers/noctalia-themes"
)


def hex_rgb(value: str) -> tuple[float, float, float]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def new_canvas() -> tuple[cairo.ImageSurface, cairo.Context]:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    ctx = cairo.Context(surface)
    ctx.set_antialias(cairo.ANTIALIAS_BEST)
    return surface, ctx


def save_with_grain(
    surface: cairo.ImageSurface, path: Path, grain: float = 2.0, seed: int = 0
) -> None:
    buf = np.frombuffer(surface.get_data(), dtype=np.uint8).reshape((H, W, 4))
    # Cairo ARGB32 on little-endian stores bytes as BGRA.
    rgb = buf[:, :, [2, 1, 0]].astype(np.float32)
    if grain > 0:
        rng = np.random.default_rng(seed)
        noise = rng.normal(0.0, grain, size=(H, W, 1)).astype(np.float32)
        rgb = np.clip(rgb + noise, 0, 255)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb.astype(np.uint8), mode="RGB").save(
        path, format="PNG", optimize=True
    )


def rounded_rect(
    ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float
) -> None:
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def draw_hanko_seal(
    ctx: cairo.Context, x: float, y: float, size: float, color: str, alpha: float = 0.86
) -> None:
    r, g, b = hex_rgb(color)
    ctx.save()
    ctx.set_source_rgba(r, g, b, alpha)
    rounded_rect(ctx, x, y, size, size, size * 0.14)
    ctx.fill()
    # Minimal carved geometric inner mark inside the seal.
    ctx.set_source_rgba(0.95, 0.92, 0.87, alpha * 0.82)
    pad = size * 0.22
    ctx.set_line_width(max(2.0, size * 0.08))
    ctx.move_to(x + pad, y + size * 0.34)
    ctx.line_to(x + size - pad, y + size * 0.34)
    ctx.move_to(x + size * 0.5, y + size * 0.22)
    ctx.line_to(x + size * 0.5, y + size - pad)
    ctx.move_to(x + pad * 1.15, y + size * 0.64)
    ctx.line_to(x + size - pad * 1.15, y + size * 0.64)
    ctx.stroke()
    ctx.restore()


# --- Field Instrument (Braun / Teenage Engineering OP-1 Field) ---


def field_chassis_grid(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, 0, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#181816"))
    bg.add_color_stop_rgb(0.55, *hex_rgb("#131311"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#0f0f0d"))
    ctx.set_source(bg)
    ctx.paint()

    # Recessed matte chassis panel.
    rounded_rect(ctx, 180, 170, W - 360, H - 340, 28)
    ctx.set_source_rgba(*hex_rgb("#1b1b18"), 0.72)
    ctx.fill_preserve()
    ctx.set_source_rgba(*hex_rgb("#35342e"), 0.9)
    ctx.set_line_width(2)
    ctx.stroke()

    # Braun precision speaker-grille dot matrix on the lower right.
    gx0, gy0 = 1480, 480
    cols, rows, step = 28, 22, 28
    for row in range(rows):
        for col in range(cols):
            dist = math.hypot((col - cols / 2 + 0.5) / 14.0, (row - rows / 2 + 0.5) / 11.0)
            if dist > 0.98:
                continue
            rad = 4.6 if dist < 0.72 else 3.4
            ctx.arc(gx0 + col * step, gy0 + row * step, rad, 0, 2 * math.pi)
            ctx.set_source_rgba(*hex_rgb("#0b0b09"), 0.85)
            ctx.fill()
            ctx.arc(gx0 + col * step, gy0 + row * step + 1.1, rad * 0.72, 0.2, math.pi - 0.2)
            ctx.set_source_rgba(*hex_rgb("#2c2b26"), 0.45)
            ctx.set_line_width(1)
            ctx.stroke()

    # Calibration scale lines on the left side.
    ctx.set_source_rgba(*hex_rgb("#3c3b35"), 0.8)
    for i in range(41):
        y = 320 + i * 20
        length = 56 if i % 10 == 0 else (32 if i % 5 == 0 else 16)
        ctx.set_line_width(2.0 if i % 10 == 0 else 1.1)
        ctx.move_to(290, y)
        ctx.line_to(290 + length, y)
        ctx.stroke()

    # Single signal-orange datum line and indicator pill.
    ctx.set_source_rgba(*hex_rgb("#ff4f00"), 0.95)
    ctx.set_line_width(3)
    ctx.move_to(290, 620)
    ctx.line_to(1160, 620)
    ctx.stroke()

    ctx.arc(1160, 620, 7, 0, 2 * math.pi)
    ctx.set_source_rgba(*hex_rgb("#ff4f00"), 1.0)
    ctx.fill()

    # Quiet sage secondary reference rule.
    ctx.set_source_rgba(*hex_rgb("#6ba398"), 0.55)
    ctx.set_line_width(1.6)
    ctx.move_to(290, 650)
    ctx.line_to(840, 650)
    ctx.stroke()

    # Subtle machined corner fasteners.
    for cx, cy in ((222, 212), (W - 222, 212), (222, H - 212), (W - 222, H - 212)):
        ctx.arc(cx, cy, 8, 0, 2 * math.pi)
        ctx.set_source_rgba(*hex_rgb("#10100e"), 0.9)
        ctx.fill_preserve()
        ctx.set_source_rgba(*hex_rgb("#3c3b35"), 0.8)
        ctx.set_line_width(1.2)
        ctx.stroke()
        ctx.move_to(cx - 4.5, cy - 3)
        ctx.line_to(cx + 4.5, cy + 3)
        ctx.stroke()

    save_with_grain(surface, path, grain=2.4, seed=101)


def field_rotary_dial(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.RadialGradient(1680, 780, 80, 1680, 780, 1800)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#21211d"))
    bg.add_color_stop_rgb(0.45, *hex_rgb("#161614"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#0f0f0d"))
    ctx.set_source(bg)
    ctx.paint()

    cx, cy = 1660, 760

    # Concentric encoder rings.
    for radius, width, col, alpha in (
        (510, 1.5, "#3c3b35", 0.6),
        (430, 1.5, "#46453e", 0.7),
        (315, 2.0, "#35342e", 0.95),
        (195, 1.4, "#46453e", 0.65),
    ):
        ctx.arc(cx, cy, radius, 0, 2 * math.pi)
        ctx.set_source_rgba(*hex_rgb(col), alpha)
        ctx.set_line_width(width)
        ctx.stroke()

    # Filled matte encoder body.
    knob = cairo.RadialGradient(cx - 70, cy - 80, 40, cx, cy, 315)
    knob.add_color_stop_rgb(0.0, *hex_rgb("#282824"))
    knob.add_color_stop_rgb(0.75, *hex_rgb("#1a1a17"))
    knob.add_color_stop_rgb(1.0, *hex_rgb("#121210"))
    ctx.arc(cx, cy, 310, 0, 2 * math.pi)
    ctx.set_source(knob)
    ctx.fill()

    # Milled radial tick marks around dial perimeter.
    for deg in range(0, 360, 6):
        ang = math.radians(deg - 90)
        major = deg % 30 == 0
        r1 = 342
        r2 = 382 if major else 362
        ctx.move_to(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1)
        ctx.line_to(cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)
        ctx.set_source_rgba(*hex_rgb("#9e9b92" if major else "#3c3b35"), 0.85 if major else 0.7)
        ctx.set_line_width(2.2 if major else 1.2)
        ctx.stroke()

    # Sage secondary sweep arc.
    ctx.arc(cx, cy, 430, math.radians(-125), math.radians(35))
    ctx.set_source_rgba(*hex_rgb("#6ba398"), 0.82)
    ctx.set_line_width(4.5)
    ctx.stroke()

    # Signal-orange 11-o'clock notch on dial cap and outer marker.
    notch_ang = math.radians(-125)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.move_to(cx + math.cos(notch_ang) * 195, cy + math.sin(notch_ang) * 195)
    ctx.line_to(cx + math.cos(notch_ang) * 282, cy + math.sin(notch_ang) * 282)
    ctx.set_source_rgba(*hex_rgb("#ff4f00"), 1.0)
    ctx.set_line_width(8)
    ctx.stroke()

    ctx.arc(cx + math.cos(notch_ang) * 430, cy + math.sin(notch_ang) * 430, 8, 0, 2 * math.pi)
    ctx.set_source_rgba(*hex_rgb("#ff4f00"), 1.0)
    ctx.fill()

    # Quiet horizontal datum lines leading from the left edge.
    ctx.set_line_cap(cairo.LINE_CAP_BUTT)
    ctx.set_source_rgba(*hex_rgb("#35342e"), 0.75)
    ctx.set_line_width(1.2)
    for y in (460, 760, 1060):
        ctx.move_to(140, y)
        ctx.line_to(980, y)
        ctx.stroke()

    save_with_grain(surface, path, grain=2.4, seed=102)


def field_frequency_plate(path: Path) -> None:
    surface, ctx = new_canvas()
    ctx.set_source_rgb(*hex_rgb("#121210"))
    ctx.paint()

    # Stepped matte anodized horizontal plates.
    bands = [
        (0, 320, "#151513"),
        (320, 420, "#191916"),
        (740, 340, "#151513"),
        (1080, 360, "#10100e"),
    ]
    for y, h, col in bands:
        ctx.rectangle(0, y, W, h)
        ctx.set_source_rgb(*hex_rgb(col))
        ctx.fill()
        ctx.move_to(0, y)
        ctx.line_to(W, y)
        ctx.set_source_rgba(*hex_rgb("#383732"), 0.65)
        ctx.set_line_width(1.2)
        ctx.stroke()

    # Fine vertical oscilloscope grid inside the center plate.
    for x in range(160, W - 120, 80):
        ctx.move_to(x, 340)
        ctx.line_to(x, 1060)
        ctx.set_source_rgba(*hex_rgb("#2c2b26"), 0.55)
        ctx.set_line_width(1.0)
        ctx.stroke()

    # Damped harmonic waveform in calm sage.
    ctx.move_to(160, 740)
    for i in range(1, 700):
        t = i / 699.0
        x = 160 + t * (W - 320)
        env = math.sin(t * math.pi) ** 1.4
        y = 740 - env * (150 * math.sin(t * 7.5 * math.pi) + 46 * math.sin(t * 15 * math.pi))
        ctx.line_to(x, y)
    ctx.set_source_rgba(*hex_rgb("#6ba398"), 0.88)
    ctx.set_line_width(3.2)
    ctx.stroke()

    # Orange reference cursor crossing the peak.
    cursor_x = 1140
    ctx.move_to(cursor_x, 340)
    ctx.line_to(cursor_x, 1060)
    ctx.set_source_rgba(*hex_rgb("#ff4f00"), 0.9)
    ctx.set_line_width(2.0)
    ctx.stroke()

    ctx.rectangle(cursor_x - 36, 320, 72, 8)
    ctx.set_source_rgb(*hex_rgb("#ff4f00"))
    ctx.fill()

    # Small amber calibration dots.
    for x in (480, 1800):
        ctx.arc(x, 740, 5, 0, 2 * math.pi)
        ctx.set_source_rgba(*hex_rgb("#d9a84e"), 0.85)
        ctx.fill()

    save_with_grain(surface, path, grain=2.4, seed=103)


# --- Meridian Islands (Aerospace optical cockpit / floating islands) ---


def meridian_orbital_horizon(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, 0, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#080b10"))
    bg.add_color_stop_rgb(0.58, *hex_rgb("#0d121a"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#06080c"))
    ctx.set_source(bg)
    ctx.paint()

    # Curved atmospheric limb far below the top bar.
    cx, cy, rad = W * 0.5, H + 2150, 2560
    glow = cairo.RadialGradient(cx, cy, rad - 180, cx, cy, rad + 220)
    glow.add_color_stop_rgba(0.0, *hex_rgb("#5ed3e6"), 0.0)
    glow.add_color_stop_rgba(0.45, *hex_rgb("#5ed3e6"), 0.24)
    glow.add_color_stop_rgba(0.55, *hex_rgb("#7ea4e8"), 0.14)
    glow.add_color_stop_rgba(1.0, *hex_rgb("#080b10"), 0.0)
    ctx.set_source(glow)
    ctx.paint()

    # Solid planetary silhouette.
    ctx.arc(cx, cy, rad, 0, 2 * math.pi)
    planet = cairo.LinearGradient(0, cy - rad, 0, H)
    planet.add_color_stop_rgb(0.0, *hex_rgb("#0f1620"))
    planet.add_color_stop_rgb(1.0, *hex_rgb("#06080c"))
    ctx.set_source(planet)
    ctx.fill()

    # Crisp optical horizon edge.
    ctx.arc(cx, cy, rad, math.radians(-125), math.radians(-55))
    ctx.set_source_rgba(*hex_rgb("#5ed3e6"), 0.72)
    ctx.set_line_width(2.2)
    ctx.stroke()

    # Fine orbital arc ticks.
    for deg in range(-112, -67, 3):
        ang = math.radians(deg)
        major = deg % 9 == 0
        r1 = rad + 26
        r2 = rad + (52 if major else 38)
        ctx.move_to(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1)
        ctx.line_to(cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)
        ctx.set_source_rgba(*hex_rgb("#919eb2"), 0.45 if major else 0.22)
        ctx.set_line_width(1.6 if major else 1.0)
        ctx.stroke()

    # Quiet amber waypoint dot.
    ang = math.radians(-83)
    wx, wy = cx + math.cos(ang) * (rad + 86), cy + math.sin(ang) * (rad + 86)
    ctx.arc(wx, wy, 5, 0, 2 * math.pi)
    ctx.set_source_rgba(*hex_rgb("#e6b450"), 0.9)
    ctx.fill()

    # Subtle starfield kept low in brightness.
    rng = np.random.default_rng(201)
    for _ in range(90):
        sx = float(rng.uniform(40, W - 40))
        sy = float(rng.uniform(60, 920))
        sr = float(rng.uniform(0.7, 1.9))
        sa = float(rng.uniform(0.12, 0.48))
        ctx.arc(sx, sy, sr, 0, 2 * math.pi)
        ctx.set_source_rgba(*hex_rgb("#eef2f7"), sa)
        ctx.fill()

    save_with_grain(surface, path, grain=2.0, seed=201)


def meridian_radar(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.RadialGradient(W * 0.52, H * 0.56, 80, W * 0.52, H * 0.56, 1750)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#141b26"))
    bg.add_color_stop_rgb(0.55, *hex_rgb("#0d1015"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#07090d"))
    ctx.set_source(bg)
    ctx.paint()

    cx, cy = W * 0.52, H * 0.56

    # Concentric latitude/range rings.
    for r, alpha in ((180, 0.35), (340, 0.28), (520, 0.22), (720, 0.16), (940, 0.11)):
        ctx.arc(cx, cy, r, 0, 2 * math.pi)
        ctx.set_source_rgba(*hex_rgb("#3f4e66"), alpha)
        ctx.set_line_width(1.3)
        ctx.stroke()

    # Crosshair meridians.
    ctx.set_source_rgba(*hex_rgb("#303a4b"), 0.55)
    ctx.set_line_width(1.1)
    ctx.move_to(cx - 1020, cy)
    ctx.line_to(cx + 1020, cy)
    ctx.move_to(cx, cy - 640)
    ctx.line_to(cx, cy + 640)
    ctx.stroke()

    # Elliptical great-circle meridian arcs.
    ctx.save()
    ctx.translate(cx, cy)
    for rx, col, alpha in ((220, "#5ed3e6", 0.35), (430, "#7ea4e8", 0.25)):
        ctx.save()
        ctx.scale(rx / 520.0, 1.0)
        ctx.arc(0, 0, 520, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*hex_rgb(col), alpha)
        ctx.set_line_width(1.6)
        ctx.stroke()
    ctx.restore()

    # Active cyan optical sweep arc.
    ctx.arc(cx, cy, 520, math.radians(-58), math.radians(-8))
    ctx.set_source_rgba(*hex_rgb("#5ed3e6"), 0.85)
    ctx.set_line_width(3.0)
    ctx.stroke()

    # Focal reticle marker and subtle amber secondary beacon.
    ang = math.radians(-30)
    px, py = cx + math.cos(ang) * 520, cy + math.sin(ang) * 520
    ctx.arc(px, py, 14, 0, 2 * math.pi)
    ctx.set_source_rgba(*hex_rgb("#5ed3e6"), 0.32)
    ctx.fill()
    ctx.arc(px, py, 5, 0, 2 * math.pi)
    ctx.set_source_rgb(*hex_rgb("#5ed3e6"))
    ctx.fill()

    ang2 = math.radians(148)
    qx, qy = cx + math.cos(ang2) * 340, cy + math.sin(ang2) * 340
    ctx.arc(qx, qy, 4.5, 0, 2 * math.pi)
    ctx.set_source_rgba(*hex_rgb("#e6b450"), 0.9)
    ctx.fill()

    save_with_grain(surface, path, grain=2.1, seed=202)


def meridian_glass_strata(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, W, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#090c12"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#101621"))
    ctx.set_source(bg)
    ctx.paint()

    # Architectural smoked-slate overlapping planes with specular hairlines.
    planes = [
        (220, 420, 1520, 760, "#121721", "#2e394b", "#5ed3e6", 0.52),
        (560, 310, 1620, 760, "#151b26", "#334157", "#7ea4e8", 0.44),
        (920, 500, 1340, 620, "#111620", "#2f3b4f", "#5ed3e6", 0.65),
    ]
    for x, y, w, h, fill, border, edge, edge_alpha in planes:
        rounded_rect(ctx, x, y, w, h, 28)
        grad = cairo.LinearGradient(x, y, x, y + h)
        grad.add_color_stop_rgba(0.0, *hex_rgb(fill), 0.86)
        grad.add_color_stop_rgba(1.0, *hex_rgb("#0a0d12"), 0.92)
        ctx.set_source(grad)
        ctx.fill_preserve()
        ctx.set_source_rgba(*hex_rgb(border), 0.55)
        ctx.set_line_width(1.4)
        ctx.stroke()

        # Subtle top specular accent line.
        ctx.move_to(x + 28, y + 1.2)
        ctx.line_to(x + min(w * 0.48, 520), y + 1.2)
        ctx.set_source_rgba(*hex_rgb(edge), edge_alpha)
        ctx.set_line_width(2.0)
        ctx.stroke()

    save_with_grain(surface, path, grain=2.1, seed=203)


# --- Sumi Ink (Dark Japanese editorial charcoal ink + vermilion seal) ---


def _mountain_ridge(
    ctx: cairo.Context, base_y: float, amp: float, seed: int, color_top: str, color_bot: str, alpha: float
) -> None:
    rng = np.random.default_rng(seed)
    xs = np.linspace(0, W, 160)
    phases = rng.uniform(0, 2 * math.pi, size=5)
    freqs = [1.0, 2.2, 4.1, 7.6, 13.0]
    weights = [0.55, 0.28, 0.14, 0.06, 0.025]
    ys = np.full_like(xs, base_y)
    for f, w, ph in zip(freqs, weights, phases):
        ys -= amp * w * np.sin(xs / W * f * math.pi + ph)

    ctx.move_to(0, H)
    for x, y in zip(xs, ys):
        ctx.line_to(float(x), float(y))
    ctx.line_to(W, H)
    ctx.close_path()

    grad = cairo.LinearGradient(0, float(ys.min()), 0, H)
    grad.add_color_stop_rgba(0.0, *hex_rgb(color_top), alpha)
    grad.add_color_stop_rgba(0.6, *hex_rgb(color_bot), alpha * 0.96)
    grad.add_color_stop_rgba(1.0, *hex_rgb(color_bot), 1.0)
    ctx.set_source(grad)
    ctx.fill()


def _draw_enso(
    ctx: cairo.Context, cx: float, cy: float, radius: float, color: str, base_alpha: float, seed: int
) -> None:
    rng = np.random.default_rng(seed)
    r, g, b = hex_rgb(color)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    start_a = math.radians(-58)
    end_a = math.radians(268)
    # Draw each bristle as a continuous stroke with variable width bands so
    # semi-transparent segments do not overlap and create radial bead artifacts.
    strokes = 34
    for s in range(strokes):
        offset_r = float(rng.normal(0, 17))
        w_base = float(rng.uniform(2.8, 11.5))
        a_base = base_alpha * float(rng.uniform(0.10, 0.34))
        tail_cutoff = float(rng.uniform(0.68, 1.0)) if s > 18 else 1.0
        steps = 160
        ctx.new_path()
        started = False
        for i in range(steps + 1):
            t = i / steps
            if t > tail_cutoff:
                break
            a = start_a + (end_a - start_a) * t
            wobble = 6.0 * math.sin(t * 5.0 + s * 0.4) + 3.0 * math.cos(t * 11.0 + s)
            rr = radius + offset_r + wobble
            px = cx + math.cos(a) * rr
            py = cy + math.sin(a) * rr
            if not started:
                ctx.move_to(px, py)
                started = True
            else:
                ctx.line_to(px, py)
        ctx.set_source_rgba(r, g, b, a_base)
        ctx.set_line_width(w_base)
        ctx.stroke()

    # Soft calligraphic weight swell along the lower belly of the circle.
    ctx.new_path()
    belly_start = math.radians(55)
    belly_end = math.radians(175)
    for i in range(90):
        t = i / 89.0
        a = belly_start + (belly_end - belly_start) * t
        rr = radius + 4.0 * math.sin(t * math.pi)
        px = cx + math.cos(a) * rr
        py = cy + math.sin(a) * rr
        if i == 0:
            ctx.move_to(px, py)
        else:
            ctx.line_to(px, py)
    ctx.set_source_rgba(r, g, b, base_alpha * 0.22)
    ctx.set_line_width(26.0)
    ctx.stroke()


def sumi_wash(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, 0, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#1c1916"))
    bg.add_color_stop_rgb(0.55, *hex_rgb("#151310"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#0f0d0c"))
    ctx.set_source(bg)
    ctx.paint()

    # Soft misty moon glow behind the ridges.
    moon = cairo.RadialGradient(1840, 440, 20, 1840, 440, 440)
    moon.add_color_stop_rgba(0.0, *hex_rgb("#e8e0d2"), 0.14)
    moon.add_color_stop_rgba(1.0, *hex_rgb("#1c1916"), 0.0)
    ctx.set_source(moon)
    ctx.paint()

    _mountain_ridge(ctx, 860, 210, 301, "#2a2520", "#171412", 0.58)
    _mountain_ridge(ctx, 980, 180, 302, "#221e1a", "#13110e", 0.78)
    _mountain_ridge(ctx, 1130, 145, 303, "#1a1714", "#0e0c0b", 0.94)

    draw_hanko_seal(ctx, 2160, 1080, 46, "#df5a41", alpha=0.88)
    save_with_grain(surface, path, grain=2.8, seed=301)


def sumi_enso_night(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.RadialGradient(1280, 720, 120, 1280, 720, 1550)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#1b1815"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#0e0c0b"))
    ctx.set_source(bg)
    ctx.paint()

    _draw_enso(ctx, 1280, 725, 330, "#d8d0c2", 0.42, seed=302)
    draw_hanko_seal(ctx, 1665, 960, 44, "#df5a41", alpha=0.90)
    save_with_grain(surface, path, grain=2.9, seed=302)


def sumi_shoji_shadow(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, W, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#12100e"))
    bg.add_color_stop_rgb(0.65, *hex_rgb("#181512"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#1d1915"))
    ctx.set_source(bg)
    ctx.paint()

    # Soft angled paper-screen light patch.
    ctx.save()
    ctx.move_to(1160, 0)
    ctx.line_to(2560, 0)
    ctx.line_to(2560, 1440)
    ctx.line_to(840, 1440)
    ctx.close_path()
    light = cairo.LinearGradient(960, 0, 2400, 1440)
    light.add_color_stop_rgba(0.0, *hex_rgb("#efeae1"), 0.0)
    light.add_color_stop_rgba(0.55, *hex_rgb("#efeae1"), 0.07)
    light.add_color_stop_rgba(1.0, *hex_rgb("#efeae1"), 0.03)
    ctx.set_source(light)
    ctx.fill()
    ctx.restore()

    # Calm shoji mullion lattice bars.
    ctx.set_source_rgba(*hex_rgb("#0c0a09"), 0.72)
    for x in (1180, 1520, 1860, 2200):
        ctx.rectangle(x, 0, 14, H)
        ctx.fill()
    for y in (260, 560, 860, 1160):
        ctx.rectangle(1020, y, W - 1020, 12)
        ctx.fill()

    # Single vermilion architectural accent rule.
    ctx.rectangle(1180, 560, 340, 4)
    ctx.set_source_rgba(*hex_rgb("#df5a41"), 0.85)
    ctx.fill()

    save_with_grain(surface, path, grain=2.6, seed=303)


# --- Washi Paper (Light Japanese unbleached cotton archive paper) ---


def _draw_washi_fibers(ctx: cairo.Context, seed: int) -> None:
    rng = np.random.default_rng(seed)
    for _ in range(180):
        x = float(rng.uniform(0, W))
        y = float(rng.uniform(0, H))
        ang = float(rng.uniform(0, math.pi))
        length = float(rng.uniform(22, 95))
        ctx.move_to(x, y)
        ctx.curve_to(
            x + math.cos(ang) * length * 0.35 + float(rng.normal(0, 6)),
            y + math.sin(ang) * length * 0.35 + float(rng.normal(0, 6)),
            x + math.cos(ang) * length * 0.7 + float(rng.normal(0, 6)),
            y + math.sin(ang) * length * 0.7 + float(rng.normal(0, 6)),
            x + math.cos(ang) * length,
            y + math.sin(ang) * length,
        )
        col = "#ffffff" if rng.random() < 0.55 else "#cfc6b6"
        ctx.set_source_rgba(*hex_rgb(col), float(rng.uniform(0.10, 0.28)))
        ctx.set_line_width(float(rng.uniform(0.7, 1.5)))
        ctx.stroke()


def washi_horizon(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, 0, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#f7f4ec"))
    bg.add_color_stop_rgb(0.6, *hex_rgb("#f1ece2"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#e7e0d3"))
    ctx.set_source(bg)
    ctx.paint()

    _draw_washi_fibers(ctx, 401)

    _mountain_ridge(ctx, 900, 195, 401, "#d9d2c4", "#ece6da", 0.62)
    _mountain_ridge(ctx, 1030, 165, 402, "#bfb7a7", "#dfd8cb", 0.64)
    _mountain_ridge(ctx, 1185, 130, 403, "#8b8377", "#cec7b8", 0.50)

    draw_hanko_seal(ctx, 2160, 1080, 48, "#b93d25", alpha=0.90)
    save_with_grain(surface, path, grain=2.4, seed=401)


def washi_enso_paper(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.RadialGradient(1280, 720, 80, 1280, 720, 1650)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#f8f5ee"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#e8e2d5"))
    ctx.set_source(bg)
    ctx.paint()

    _draw_washi_fibers(ctx, 402)
    _draw_enso(ctx, 1280, 725, 330, "#24201c", 0.45, seed=402)
    draw_hanko_seal(ctx, 1665, 960, 44, "#b93d25", alpha=0.92)
    save_with_grain(surface, path, grain=2.5, seed=402)


def washi_indigo_folds(path: Path) -> None:
    surface, ctx = new_canvas()
    bg = cairo.LinearGradient(0, 0, W, H)
    bg.add_color_stop_rgb(0.0, *hex_rgb("#f5f1e9"))
    bg.add_color_stop_rgb(1.0, *hex_rgb("#eae3d6"))
    ctx.set_source(bg)
    ctx.paint()

    _draw_washi_fibers(ctx, 403)

    # Folded architectural paper planes.
    folds = [
        ([(0, 1060), (960, 620), (1540, 1440), (0, 1440)], "#e5ddd0", "#d4cbb9"),
        ([(960, 620), (2560, 380), (2560, 1440), (1540, 1440)], "#efe9de", "#dfd7c7"),
        ([(1640, 0), (2560, 0), (2560, 560), (1440, 320)], "#ebe5d9", "#d8d0c0"),
    ]
    for pts, c1, c2 in folds:
        ctx.move_to(*pts[0])
        for pt in pts[1:]:
            ctx.line_to(*pt)
        ctx.close_path()
        grad = cairo.LinearGradient(pts[0][0], pts[0][1], pts[2][0], pts[2][1])
        grad.add_color_stop_rgb(0.0, *hex_rgb(c1))
        grad.add_color_stop_rgb(1.0, *hex_rgb(c2))
        ctx.set_source(grad)
        ctx.fill_preserve()
        ctx.set_source_rgba(*hex_rgb("#c7bfb0"), 0.55)
        ctx.set_line_width(1.2)
        ctx.stroke()

    # Indigo + vermilion hairline editorial accent along the main crease.
    ctx.move_to(120, 620)
    ctx.line_to(960, 620)
    ctx.set_source_rgba(*hex_rgb("#335c6e"), 0.72)
    ctx.set_line_width(2.0)
    ctx.stroke()

    ctx.move_to(960, 620)
    ctx.line_to(1110, 620)
    ctx.set_source_rgba(*hex_rgb("#b93d25"), 0.90)
    ctx.set_line_width(2.6)
    ctx.stroke()

    save_with_grain(surface, path, grain=2.4, seed=403)


JOBS = [
    ("field-instrument/01-chassis-grid.png", field_chassis_grid),
    ("field-instrument/02-rotary-dial.png", field_rotary_dial),
    ("field-instrument/03-frequency-plate.png", field_frequency_plate),
    ("meridian-islands/01-orbital-horizon.png", meridian_orbital_horizon),
    ("meridian-islands/02-radar-meridian.png", meridian_radar),
    ("meridian-islands/03-glass-strata.png", meridian_glass_strata),
    ("sumi-ink/01-sumi-wash.png", sumi_wash),
    ("sumi-ink/02-enso-night.png", sumi_enso_night),
    ("sumi-ink/03-shoji-shadow.png", sumi_shoji_shadow),
    ("washi-paper/01-washi-horizon.png", washi_horizon),
    ("washi-paper/02-enso-paper.png", washi_enso_paper),
    ("washi-paper/03-indigo-folds.png", washi_indigo_folds),
]


def main() -> None:
    for rel, builder in JOBS:
        target = OUT_ROOT / rel
        builder(target)
        print(f"generated {target.relative_to(OUT_ROOT.parents[3])}")


if __name__ == "__main__":
    main()
