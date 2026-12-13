#!/usr/bin/env python3
"""
Dynamic Theme & Wallpaper Engine for Hyprland / Waybar / Rofi / SwayNC.

Supports:
  - Curated themes with per-theme wallpaper folders (~/.config/themes/<name>/wallpapers/)
  - Dynamic wallpaper color extraction (Python + Pillow) with guaranteed readable contrast
  - Waypaper post_command hook (--from-wallpaper <path>)
  - Live zero-flicker hot-reload for Waybar, SwayNC, Rofi/Wi-Fi, and Hyprland borders
"""

from __future__ import annotations

import argparse
import colorsys
from concurrent.futures import ThreadPoolExecutor
import configparser
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageOps
except ImportError:
    Image = None
    ImageDraw = None
    ImageOps = None

CONFIG_DIR = Path.home() / ".config"
THEMES_DIR = CONFIG_DIR / "themes"
THUMB_CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "theme-thumbs"
WALLPAPER_THEMES_ROOT = Path.home() / "Pictures" / "Wallpapers" / "themes"
ALT_WALLPAPER_THEMES_ROOT = Path.home() / "Pictures" / "wallpaper" / "themes"
STATE_FILE = THEMES_DIR / "state.json"
WAYBAR_COLORS = CONFIG_DIR / "waybar" / "colors" / "active.css"
ROFI_COLORS = CONFIG_DIR / "rofi" / "colors" / "active.rasi"
SWAYNC_COLORS = CONFIG_DIR / "swaync" / "colors.css"
HYPR_THEME_LUA = CONFIG_DIR / "hypr" / "theme-colors.lua"
GTK3_CSS = CONFIG_DIR / "gtk-3.0" / "gtk.css"
GTK3_DARK_CSS = CONFIG_DIR / "gtk-3.0" / "gtk-dark.css"
GTK4_CSS = CONFIG_DIR / "gtk-4.0" / "gtk.css"
GTK4_DARK_CSS = CONFIG_DIR / "gtk-4.0" / "gtk-dark.css"
QT6CT_CONF = CONFIG_DIR / "qt6ct" / "qt6ct.conf"
QT6CT_COLORS = CONFIG_DIR / "qt6ct" / "colors" / "active.conf"
KDEGLOBALS = CONFIG_DIR / "kdeglobals"
WAYPAPER_CONFIG = CONFIG_DIR / "waypaper" / "config.ini"
ISLAND_EVENT_FILE = Path("/tmp/waybar_island_event.json")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

DEFAULT_PALETTE: dict[str, str] = {
    "bg0": "#11111b",
    "bg1": "#1e1e2e",
    "bg2": "#313244",
    "fg0": "#cdd6f4",
    "fg1": "#a6adc8",
    "accent": "#cba6f7",
    "accent2": "#89b4fa",
    "green": "#a6e3a1",
    "yellow": "#f9e2af",
    "red": "#f38ba8",
    "border": "#45475a",
}


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.strip().lstrip("#")
    if len(h) == 8:
        h = h[:6]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{int(clamp(rgb[0], 0, 255)):02x}{int(clamp(rgb[1], 0, 255)):02x}{int(clamp(rgb[2], 0, 255)):02x}"


def hls_to_hex(h: float, l: float, s: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, clamp(l, 0.0, 1.0), clamp(s, 0.0, 1.0))
    return rgb_to_hex((round(r * 255), round(g * 255), round(b * 255)))


def hex_to_rgba_css(hex_str: str, alpha: float) -> str:
    r, g, b = hex_to_rgb(hex_str)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def hex_to_rgb_triplet(hex_str: str) -> str:
    r, g, b = hex_to_rgb(hex_str)
    return f"{r}, {g}, {b}"


def hex_to_rofi_alpha(hex_str: str, alpha: float) -> str:
    h = hex_str.strip().lstrip("#")[:6].upper()
    a = int(round(clamp(alpha, 0.0, 1.0) * 255))
    return f"#{h}{a:02X}"


def hex_to_hypr_rgba(hex_str: str, alpha_hex: str = "ee") -> str:
    h = hex_str.strip().lstrip("#")[:6].lower()
    return f"rgba({h}{alpha_hex})"


def hex_to_qt_argb(hex_str: str, alpha_hex: str = "ff") -> str:
    h = hex_str.strip().lstrip("#")[:6].lower()
    return f"#{alpha_hex.lower()}{h}"


def blend_hex(hex_a: str, hex_b: str, t: float) -> str:
    ra, ga, ba = hex_to_rgb(hex_a)
    rb, gb, bb = hex_to_rgb(hex_b)
    return rgb_to_hex(
        (
            round(ra * (1.0 - t) + rb * t),
            round(ga * (1.0 - t) + gb * t),
            round(ba * (1.0 - t) + bb * t),
        )
    )


def _write_text_replacing_symlink(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    path.write_text(content, encoding="utf-8")


def hue_distance(h1: float, h2: float) -> float:
    d = abs((h1 % 1.0) - (h2 % 1.0))
    return min(d, 1.0 - d)


def extract_palette_from_image(image_path: Path) -> dict[str, str]:
    """Extract a cohesive, high-contrast dark palette from a wallpaper image."""
    if Image is None or not image_path or not image_path.exists():
        return dict(DEFAULT_PALETTE)

    try:
        with Image.open(image_path) as raw:
            img = raw.convert("RGB")
            img.thumbnail((160, 160))
            quantized = img.quantize(colors=24, method=Image.Quantize.MEDIANCUT)
            palette_data = quantized.getpalette() or []
            color_counts = quantized.getcolors(maxcolors=256) or []

        clusters: list[dict[str, float]] = []
        total_pixels = sum(c for c, _ in color_counts) or 1

        for count, idx in sorted(color_counts, key=lambda item: item[0], reverse=True):
            base = idx * 3
            if base + 2 >= len(palette_data):
                continue
            r, g, b = palette_data[base : base + 3]
            h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            weight = count / total_pixels
            clusters.append({"h": h, "l": l, "s": s, "w": weight})

        if not clusters:
            return dict(DEFAULT_PALETTE)

        # Pick base hue from the most prominent reasonably-colored cluster
        colored = [c for c in clusters if c["s"] >= 0.14]
        base_cluster = colored[0] if colored else clusters[0]
        base_hue = base_cluster["h"]
        base_sat = base_cluster["s"]

        # Pick vibrant primary accent: balance saturation, prominence, and mid-tone clarity
        def accent_score(c: dict[str, float]) -> float:
            l_bonus = 1.0 - abs(c["l"] - 0.55) * 1.35
            return (c["s"] ** 1.35) * max(l_bonus, 0.15) * (0.35 + c["w"] * 2.5)

        ranked_accents = sorted(clusters, key=accent_score, reverse=True)
        primary = ranked_accents[0]
        acc_h = primary["h"]
        acc_s = clamp(max(primary["s"], 0.45), 0.45, 0.85)
        acc_l = clamp(primary["l"], 0.62, 0.76)

        # Pick secondary accent with distinct hue
        secondary = None
        for cand in ranked_accents[1:]:
            if hue_distance(cand["h"], acc_h) >= 0.10 and cand["s"] >= 0.22:
                secondary = cand
                break

        if secondary is not None:
            acc2_h = secondary["h"]
            acc2_s = clamp(max(secondary["s"], 0.42), 0.42, 0.82)
            acc2_l = clamp(secondary["l"], 0.64, 0.78)
        else:
            acc2_h = (acc_h + 0.12) % 1.0
            acc2_s = clamp(acc_s * 0.92, 0.40, 0.80)
            acc2_l = clamp(acc_l + 0.04, 0.64, 0.80)

        # Deep, subtly-tinted surfaces so text and frosted glass always look clean
        surf_s = clamp(base_sat * 0.42, 0.06, 0.26)
        bg0 = hls_to_hex(base_hue, 0.085, surf_s)
        bg1 = hls_to_hex(base_hue, 0.130, surf_s * 0.92)
        bg2 = hls_to_hex(base_hue, 0.185, surf_s * 0.88)
        border = hls_to_hex(acc_h, 0.30, clamp(acc_s * 0.48, 0.12, 0.34))

        fg0 = hls_to_hex(base_hue, 0.93, clamp(surf_s * 0.60, 0.04, 0.14))
        fg1 = hls_to_hex(base_hue, 0.69, clamp(surf_s * 0.55, 0.04, 0.14))

        # Semantic accents softly harmonized with wallpaper saturation
        sem_s = clamp((acc_s + 0.62) / 2.0, 0.48, 0.78)
        green = hls_to_hex(0.37, 0.70, sem_s)
        yellow = hls_to_hex(0.11, 0.74, sem_s)
        red = hls_to_hex(0.97, 0.70, sem_s)

        return {
            "bg0": bg0,
            "bg1": bg1,
            "bg2": bg2,
            "fg0": fg0,
            "fg1": fg1,
            "accent": hls_to_hex(acc_h, acc_l, acc_s),
            "accent2": hls_to_hex(acc2_h, acc2_l, acc2_s),
            "green": green,
            "yellow": yellow,
            "red": red,
            "border": border,
        }
    except Exception:
        return dict(DEFAULT_PALETTE)


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "active_theme": "catppuccin-mocha",
        "active_wallpaper": "",
        "theme_wallpapers": {},
        "palette": dict(DEFAULT_PALETTE),
    }


def save_state(state: dict[str, Any]) -> None:
    THEMES_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def get_waypaper_current_wallpaper() -> Path | None:
    if not WAYPAPER_CONFIG.exists():
        return None
    cp = configparser.ConfigParser()
    try:
        cp.read(WAYPAPER_CONFIG, encoding="utf-8")
        raw = cp.get("Settings", "wallpaper", fallback="").strip()
        if raw:
            return Path(os.path.expanduser(raw))
    except Exception:
        return None
    return None


def resolve_wallpaper_root() -> Path:
    """Prefer ~/Pictures/Wallpapers/themes, falling back to ~/Pictures/wallpaper/themes if only that exists."""
    if ALT_WALLPAPER_THEMES_ROOT.is_dir() and not WALLPAPER_THEMES_ROOT.is_dir():
        return ALT_WALLPAPER_THEMES_ROOT
    return WALLPAPER_THEMES_ROOT


def list_theme_wallpapers(theme_id: str, theme_dir: Path | None = None) -> list[Path]:
    """Scan Pictures/Wallpapers/themes/<id>/ (plus fallback folders) for wallpaper images."""
    candidate_dirs: list[Path] = [
        WALLPAPER_THEMES_ROOT / theme_id,
        WALLPAPER_THEMES_ROOT / theme_id / "wallpapers",
        ALT_WALLPAPER_THEMES_ROOT / theme_id,
        ALT_WALLPAPER_THEMES_ROOT / theme_id / "wallpapers",
    ]
    if theme_dir is not None:
        candidate_dirs.append(theme_dir / "wallpapers")

    seen: set[Path] = set()
    files: list[Path] = []
    for d in candidate_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    files.append(p)
    return files


def discover_themes() -> list[dict[str, Any]]:
    """Return sorted metadata for all themes from ~/.config/themes and Pictures/Wallpapers/themes."""
    themes_by_id: dict[str, dict[str, Any]] = {}

    if THEMES_DIR.is_dir():
        for entry in sorted(THEMES_DIR.iterdir(), key=lambda x: x.name.lower()):
            if not entry.is_dir() or entry.name in {"scripts", "__pycache__"} or entry.name.startswith("."):
                continue
            meta_path = entry / "theme.json"
            meta: dict[str, Any] = {}
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            themes_by_id[entry.name] = {
                "id": entry.name,
                "name": meta.get("name", entry.name.replace("-", " ").replace("_", " ").title()),
                "icon": meta.get("icon", "󰏘"),
                "mode": meta.get("mode", "curated" if "palette" in meta else "dynamic"),
                "dynamic_from_wallpaper": bool(meta.get("dynamic_from_wallpaper", False)),
                "palette": meta.get("palette"),
                "dir": entry,
                "wallpapers": list_theme_wallpapers(entry.name, entry),
            }

    # Auto-discover custom theme folders placed directly under Pictures/Wallpapers/themes/<name>/
    for root in (WALLPAPER_THEMES_ROOT, ALT_WALLPAPER_THEMES_ROOT):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda x: x.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if entry.name not in themes_by_id:
                themes_by_id[entry.name] = {
                    "id": entry.name,
                    "name": entry.name.replace("-", " ").replace("_", " ").title(),
                    "icon": "󰋩",
                    "mode": "dynamic",
                    "dynamic_from_wallpaper": True,
                    "palette": None,
                    "dir": entry,
                    "wallpapers": list_theme_wallpapers(entry.name),
                }

    themes = list(themes_by_id.values())
    themes.sort(key=lambda t: (0 if t["id"] == "auto-wallpaper" else 1, t["name"].lower()))
    return themes


def init_wallpaper_dirs() -> list[Path]:
    """Ensure Pictures/Wallpapers/themes/<theme-id>/ folders exist for all known themes."""
    root = resolve_wallpaper_root()
    created: list[Path] = []
    for t in discover_themes():
        target = root / t["id"]
        target.mkdir(parents=True, exist_ok=True)
        created.append(target)
    return created


def find_theme(theme_id: str) -> dict[str, Any] | None:
    for t in discover_themes():
        if t["id"] == theme_id:
            return t
    return None


def _rounded_mask(size: int, radius: int):
    scale = 2
    big_size = size * scale
    mask = Image.new("L", (big_size, big_size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(
        (0, 0, big_size - 1, big_size - 1),
        radius=radius * scale,
        fill=255,
    )
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def _thumb_cache_path(image_path: Path, size: int, radius: int) -> Path | None:
    try:
        resolved = image_path.resolve()
        st = resolved.stat()
    except OSError:
        return None
    key_raw = f"v1|{resolved}|{st.st_mtime_ns}|{st.st_size}|{size}|{radius}"
    digest = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:20]
    return THUMB_CACHE_DIR / f"{size}_{digest}.png"


def ensure_thumbnail(image_path: Path, size: int = 256, radius: int = 22) -> str:
    """Return path to a cached rounded square PNG thumbnail for Rofi."""
    if not image_path or not image_path.exists():
        return ""
    if Image is None or ImageOps is None or ImageDraw is None:
        return str(image_path)

    cache_path = _thumb_cache_path(image_path, size, radius)
    if cache_path is None:
        return str(image_path)
    if cache_path.exists():
        return str(cache_path)

    THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
    try:
        with Image.open(image_path) as raw:
            if getattr(raw, "is_animated", False):
                raw.seek(0)
            rgb = raw.convert("RGB")
            fitted = ImageOps.fit(rgb, (size, size), method=Image.Resampling.LANCZOS)
        rgba = fitted.convert("RGBA")
        rgba.putalpha(_rounded_mask(size, radius))
        rgba.save(tmp_path, format="PNG", optimize=False, compress_level=1)
        os.replace(tmp_path, cache_path)
        return str(cache_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return str(image_path)


def ensure_thumbnails_parallel(paths: list[Path], size: int = 256, radius: int = 22) -> dict[Path, str]:
    """Generate missing thumbnails concurrently for fast menu opening."""
    results: dict[Path, str] = {}
    missing: list[Path] = []
    for p in paths:
        cp = _thumb_cache_path(p, size, radius)
        if cp is not None and cp.exists():
            results[p] = str(cp)
        else:
            missing.append(p)

    if missing:
        workers = min(8, os.cpu_count() or 4, len(missing))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for p, out in zip(missing, pool.map(lambda img: ensure_thumbnail(img, size=size, radius=radius), missing)):
                results[p] = out
    return results


def ensure_swatch_icon(theme_id: str, palette: dict[str, str] | None, size: int = 96, radius: int = 18) -> str:
    """Generate a cached palette swatch PNG icon for themes without wallpapers."""
    if Image is None or ImageDraw is None:
        return ""
    pal = dict(DEFAULT_PALETTE)
    if palette:
        pal.update(palette)

    sig = hashlib.sha1(
        f"swatch_v1|{theme_id}|{pal['bg1']}|{pal['accent']}|{pal['accent2']}|{pal['green']}|{pal['yellow']}|{pal['red']}|{size}".encode("utf-8")
    ).hexdigest()[:16]
    cache_path = THUMB_CACHE_DIR / f"swatch_{size}_{sig}.png"
    if cache_path.exists():
        return str(cache_path)

    THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
    try:
        img = Image.new("RGBA", (size, size), (*hex_to_rgb(pal["bg1"]), 255))
        draw = ImageDraw.Draw(img)
        # Subtle inner panel + 4 vibrant palette bars
        pad = max(8, size // 8)
        colors = [pal["accent"], pal["accent2"], pal["green"], pal["yellow"]]
        bar_gap = max(4, size // 18)
        total_w = size - 2 * pad
        bar_w = (total_w - bar_gap * (len(colors) - 1)) // len(colors)
        top = pad + size // 10
        bot = size - pad - size // 10
        for idx, col in enumerate(colors):
            x0 = pad + idx * (bar_w + bar_gap)
            x1 = x0 + bar_w
            draw.rounded_rectangle((x0, top, x1, bot), radius=max(4, bar_w // 2), fill=(*hex_to_rgb(col), 255))

        img.putalpha(_rounded_mask(size, radius))
        img.save(tmp_path, format="PNG", optimize=False, compress_level=1)
        os.replace(tmp_path, cache_path)
        return str(cache_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return ""


def _rect_thumb_cache_path(image_path: Path, width: int, height: int) -> Path | None:
    try:
        resolved = image_path.resolve()
        st = resolved.stat()
    except OSError:
        return None
    key_raw = f"rect_v1|{resolved}|{st.st_mtime_ns}|{st.st_size}|{width}x{height}"
    digest = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:20]
    return THUMB_CACHE_DIR / f"rect_{width}x{height}_{digest}.jpg"


def ensure_rect_thumbnail(image_path: Path, width: int = 440, height: int = 248) -> str:
    """Return path to a cached 16:9 rectangular JPEG thumbnail for the carousel."""
    if not image_path or not image_path.exists():
        return ""
    if Image is None or ImageOps is None:
        return str(image_path)

    cache_path = _rect_thumb_cache_path(image_path, width, height)
    if cache_path is None:
        return str(image_path)
    if cache_path.exists():
        return str(cache_path)

    THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
    try:
        with Image.open(image_path) as raw:
            if getattr(raw, "is_animated", False):
                raw.seek(0)
            rgb = raw.convert("RGB")
            fitted = ImageOps.fit(rgb, (width, height), method=Image.Resampling.LANCZOS)
        fitted.save(tmp_path, format="JPEG", quality=88, optimize=False)
        os.replace(tmp_path, cache_path)
        return str(cache_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return str(image_path)


def ensure_rect_thumbnails_parallel(
    paths: list[Path], width: int = 440, height: int = 248
) -> dict[Path, str]:
    """Generate missing 16:9 rectangular thumbnails concurrently."""
    results: dict[Path, str] = {}
    missing: list[Path] = []
    for p in paths:
        cp = _rect_thumb_cache_path(p, width, height)
        if cp is not None and cp.exists():
            results[p] = str(cp)
        else:
            missing.append(p)

    if missing:
        workers = min(8, os.cpu_count() or 4, len(missing))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for p, out in zip(
                missing,
                pool.map(lambda img: ensure_rect_thumbnail(img, width=width, height=height), missing),
            ):
                results[p] = out
    return results


def ensure_rect_swatch(
    theme_id: str, palette: dict[str, str] | None, width: int = 440, height: int = 248
) -> str:
    """Generate a sleek 16:9 palette preview card for themes without wallpapers."""
    if Image is None or ImageDraw is None:
        return ""
    pal = dict(DEFAULT_PALETTE)
    if palette:
        pal.update(palette)

    sig = hashlib.sha1(
        f"rswatch_v1|{theme_id}|{pal['bg0']}|{pal['bg1']}|{pal['bg2']}|{pal['accent']}|{pal['accent2']}|{pal['green']}|{pal['yellow']}|{pal['red']}|{width}x{height}".encode("utf-8")
    ).hexdigest()[:16]
    cache_path = THUMB_CACHE_DIR / f"rswatch_{width}x{height}_{sig}.jpg"
    if cache_path.exists():
        return str(cache_path)

    THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
    try:
        bg0 = hex_to_rgb(pal["bg0"])
        bg1 = hex_to_rgb(pal["bg1"])
        acc = hex_to_rgb(pal["accent"])
        acc2 = hex_to_rgb(pal["accent2"])

        # Smooth diagonal ambient gradient backdrop
        img = Image.new("RGB", (width, height), bg0)
        px = img.load()
        for y in range(height):
            ty = y / max(1, height - 1)
            for x in range(width):
                tx = x / max(1, width - 1)
                t = tx * 0.65 + ty * 0.35
                # Subtle glow from accent & accent2 corners
                g1 = max(0.0, 1.0 - ((tx - 0.18) ** 2 + (ty - 0.22) ** 2) * 2.2) * 0.28
                g2 = max(0.0, 1.0 - ((tx - 0.82) ** 2 + (ty - 0.30) ** 2) * 2.2) * 0.24
                r = int(clamp(bg0[0] * (1 - t) + bg1[0] * t + acc[0] * g1 + acc2[0] * g2, 0, 255))
                g = int(clamp(bg0[1] * (1 - t) + bg1[1] * t + acc[1] * g1 + acc2[1] * g2, 0, 255))
                b = int(clamp(bg0[2] * (1 - t) + bg1[2] * t + acc[2] * g1 + acc2[2] * g2, 0, 255))
                px[x, y] = (r, g, b)

        draw = ImageDraw.Draw(img)
        # Centered sleek palette swatch pills
        colors = [pal["accent"], pal["accent2"], pal["green"], pal["yellow"], pal["red"]]
        pill_w = 50
        pill_h = 84
        gap = 16
        total_w = len(colors) * pill_w + (len(colors) - 1) * gap
        start_x = (width - total_w) // 2
        top_y = (height - pill_h) // 2 - 14
        for idx, col in enumerate(colors):
            x0 = start_x + idx * (pill_w + gap)
            draw.rounded_rectangle(
                (x0, top_y, x0 + pill_w, top_y + pill_h),
                radius=14,
                fill=hex_to_rgb(col),
            )

        img.save(tmp_path, format="JPEG", quality=90, optimize=False)
        os.replace(tmp_path, cache_path)
        return str(cache_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return ""


def get_theme_preview_icon(theme: dict[str, Any], state: dict[str, Any]) -> str:
    """Return a cached 96x96 preview icon (active/first wallpaper or palette swatch)."""
    wallpapers: list[Path] = theme["wallpapers"]
    if wallpapers:
        saved_str = state.get("theme_wallpapers", {}).get(theme["id"], "")
        chosen = Path(saved_str) if saved_str and Path(saved_str) in wallpapers else wallpapers[0]
        return ensure_thumbnail(chosen, size=96, radius=18)
    return ensure_swatch_icon(theme["id"], theme.get("palette"), size=96, radius=18)


def pretty_wallpaper_name(wp: Path) -> str:
    name = wp.stem.replace("_", " ").replace("-", " ")
    # Collapse repeated spaces
    return " ".join(name.split()) or wp.name


def set_wallpaper(wallpaper_path: Path) -> bool:
    if not wallpaper_path or not wallpaper_path.exists():
        return False

    awww_bin = shutil.which("awww")
    if awww_bin:
        cmd = [
            awww_bin,
            "img",
            str(wallpaper_path),
            "--transition-type",
            "grow",
            "--transition-pos",
            "0.85,0.95",
            "--transition-duration",
            "1.4",
            "--transition-fps",
            "60",
        ]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass
    return False


def write_waybar_colors(palette: dict[str, str]) -> None:
    WAYBAR_COLORS.parent.mkdir(parents=True, exist_ok=True)
    # Blend a touch of light into bg2 for authentic luminous Apple Liquid Glass
    r2, g2, b2 = hex_to_rgb(palette["bg2"])
    ra, ga, ba = hex_to_rgb(palette["accent"])
    glass_tint = (
        int(r2 * 0.72 + ra * 0.16 + 255 * 0.12),
        int(g2 * 0.72 + ga * 0.16 + 255 * 0.12),
        int(b2 * 0.72 + ba * 0.16 + 255 * 0.12),
    )
    glass_tint_hex = rgb_to_hex(glass_tint)

    content = f"""/* Auto-generated by theme-apply.py — do not edit manually */
@define-color bg0 {palette['bg0']};
@define-color bg1 {palette['bg1']};
@define-color bg2 {palette['bg2']};
@define-color fg0 {palette['fg0']};
@define-color fg1 {palette['fg1']};
@define-color accent {palette['accent']};
@define-color accent2 {palette['accent2']};
@define-color ac0 {palette['green']};
@define-color ac1 {palette['accent2']};
@define-color ac2 {palette['accent']};
@define-color ac3 {palette['yellow']};
@define-color ac4 {palette['red']};
@define-color border {palette['border']};

/* Apple Liquid Glass translucent surfaces (all >= 0.24 alpha so Hyprland clips blur cleanly to oval pills) */
@define-color glass_top rgba(255, 255, 255, 0.25);
@define-color glass_mid {hex_to_rgba_css(glass_tint_hex, 0.30)};
@define-color glass_bot {hex_to_rgba_css(palette['bg1'], 0.36)};
@define-color glass_hover_top rgba(255, 255, 255, 0.34);
@define-color glass_hover_bot {hex_to_rgba_css(glass_tint_hex, 0.44)};
@define-color glass_border rgba(255, 255, 255, 0.24);
@define-color glass_border_top rgba(255, 255, 255, 0.46);
@define-color glass_highlight rgba(255, 255, 255, 0.34);
@define-color tooltip_bg {hex_to_rgba_css(palette['bg1'], 0.72)};
@define-color accent_soft {hex_to_rgba_css(palette['accent'], 0.28)};
@define-color accent_glow {hex_to_rgba_css(palette['accent'], 0.62)};
"""
    WAYBAR_COLORS.write_text(content, encoding="utf-8")


def write_rofi_colors(palette: dict[str, str]) -> None:
    ROFI_COLORS.parent.mkdir(parents=True, exist_ok=True)
    r2, g2, b2 = hex_to_rgb(palette["bg2"])
    ra, ga, ba = hex_to_rgb(palette["accent"])
    glass_tint_hex = rgb_to_hex(
        (
            int(r2 * 0.72 + ra * 0.14 + 255 * 0.14),
            int(g2 * 0.72 + ga * 0.14 + 255 * 0.14),
            int(b2 * 0.72 + ba * 0.14 + 255 * 0.14),
        )
    )
    content = f"""/* Auto-generated by theme-apply.py — do not edit manually */
* {{
    background:          {hex_to_rofi_alpha(palette['bg1'], 0.56)};
    background-solid:    {hex_to_rofi_alpha(palette['bg0'], 0.96)};
    background-alt:      {hex_to_rofi_alpha(glass_tint_hex, 0.42)};
    background-elevated: {hex_to_rofi_alpha(glass_tint_hex, 0.58)};
    foreground:          {hex_to_rofi_alpha(palette['fg0'], 1.00)};
    foreground-muted:    {hex_to_rofi_alpha(palette['fg1'], 0.92)};
    selected:            {hex_to_rofi_alpha(palette['accent'], 1.00)};
    selected-bg:         {hex_to_rofi_alpha(palette['accent'], 0.28)};
    selected-fg:         {hex_to_rofi_alpha(palette['bg0'], 1.00)};
    active:              {hex_to_rofi_alpha(palette['green'], 1.00)};
    urgent:              {hex_to_rofi_alpha(palette['red'], 1.00)};
    border-col:          #FFFFFF44;
    accent-border:       {hex_to_rofi_alpha(palette['accent'], 0.58)};
}}
"""
    ROFI_COLORS.write_text(content, encoding="utf-8")


def write_swaync_colors(palette: dict[str, str]) -> None:
    SWAYNC_COLORS.parent.mkdir(parents=True, exist_ok=True)
    content = f"""/* Auto-generated by theme-apply.py — do not edit manually */
:root {{
  --cc-bg: {hex_to_rgba_css(palette['bg0'], 0.84)};
  --noti-border-color: {hex_to_rgba_css(palette['accent'], 0.24)};
  --noti-bg: {hex_to_rgb_triplet(palette['bg1'])};
  --noti-bg-alpha: 0.86;
  --noti-bg-darker: {hex_to_rgba_css(palette['bg0'], 0.92)};
  --noti-bg-hover: {hex_to_rgba_css(palette['bg2'], 0.92)};
  --noti-bg-focus: {hex_to_rgba_css(palette['accent'], 0.22)};
  --noti-close-bg: {hex_to_rgba_css(palette['bg2'], 0.85)};
  --noti-close-bg-hover: {hex_to_rgba_css(palette['red'], 0.85)};
  --text-color: {palette['fg0']};
  --text-color-muted: {palette['fg1']};
  --text-color-disabled: {hex_to_rgba_css(palette['fg1'], 0.55)};
  --bg-selected: {palette['accent']};
  --accent: {palette['accent']};
  --accent-2: {palette['accent2']};
  --accent-soft: {hex_to_rgba_css(palette['accent'], 0.20)};
  --green: {palette['green']};
  --yellow: {palette['yellow']};
  --red: {palette['red']};
  --surface: {hex_to_rgba_css(palette['bg1'], 0.88)};
  --surface-alt: {hex_to_rgba_css(palette['bg2'], 0.88)};
  --surface-border: {hex_to_rgba_css(palette['border'], 0.55)};
  --on-accent: {palette['bg0']};
}}

@define-color cc-bg {hex_to_rgba_css(palette['bg0'], 0.84)};
@define-color noti-bg {hex_to_rgba_css(palette['bg1'], 0.86)};
@define-color noti-bg-darker {hex_to_rgba_css(palette['bg0'], 0.92)};
@define-color noti-bg-hover {hex_to_rgba_css(palette['bg2'], 0.92)};
@define-color noti-border-color {hex_to_rgba_css(palette['accent'], 0.24)};
@define-color text-color {palette['fg0']};
@define-color text-color-muted {palette['fg1']};
@define-color bg-selected {palette['accent']};
@define-color accent {palette['accent']};
@define-color accent2 {palette['accent2']};
@define-color green {palette['green']};
@define-color yellow {palette['yellow']};
@define-color red {palette['red']};
@define-color on-accent {palette['bg0']};
"""
    SWAYNC_COLORS.write_text(content, encoding="utf-8")


def compute_hypr_shadow_colors(palette: dict[str, str]) -> tuple[str, str]:
    """Return dark, subtly theme-tinted (active, inactive) Hyprland shadow colors."""
    r, g, b = hex_to_rgb(palette["accent"])
    acc_h, _acc_l, acc_s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    dark_active_hex = hls_to_hex(acc_h, 0.09, clamp(acc_s * 0.45, 0.08, 0.32))
    shadow_active = hex_to_hypr_rgba(dark_active_hex, "aa")
    shadow_inactive = hex_to_hypr_rgba(palette["bg0"], "66")
    return shadow_active, shadow_inactive


def write_hypr_colors(palette: dict[str, str]) -> None:
    HYPR_THEME_LUA.parent.mkdir(parents=True, exist_ok=True)
    active_c1 = hex_to_hypr_rgba(palette["accent"], "ee")
    active_c2 = hex_to_hypr_rgba(palette["accent2"], "ee")
    inactive_c = hex_to_hypr_rgba(palette["border"], "88")
    shadow_active, shadow_inactive = compute_hypr_shadow_colors(palette)
    content = f"""-- Auto-generated by theme-apply.py — do not edit manually
return {{
    active_border = {{ colors = {{"{active_c1}", "{active_c2}"}}, angle = 45 }},
    inactive_border = "{inactive_c}",
    shadow_color = "{shadow_active}",
    shadow_color_inactive = "{shadow_inactive}",
}}
"""
    HYPR_THEME_LUA.write_text(content, encoding="utf-8")


def write_gtk_colors(palette: dict[str, str]) -> None:
    """Write GTK4 (Libadwaita / Nautilus) and GTK3 (adw-gtk3-dark) theme color overrides."""
    bg0 = palette["bg0"]
    bg1 = palette["bg1"]
    bg2 = palette["bg2"]
    fg0 = palette["fg0"]
    fg1 = palette["fg1"]
    acc = palette["accent"]
    acc2 = palette["accent2"]
    green = palette["green"]
    yellow = palette["yellow"]
    red = palette["red"]
    border = palette["border"]

    # Slightly lifted card & sidebar tones for clean depth
    card_bg = blend_hex(bg1, bg2, 0.55)
    sidebar_bg = blend_hex(bg0, bg1, 0.65)
    header_bg = blend_hex(bg0, bg1, 0.80)

    gtk4_content = f"""/* Auto-generated by theme-apply.py — do not edit manually */
/* Libadwaita / GTK4 dynamic theme variables (Nautilus & GTK4 apps) */
@define-color accent_color {acc};
@define-color accent_bg_color {acc};
@define-color accent_fg_color {bg0};
@define-color destructive_color {red};
@define-color destructive_bg_color {red};
@define-color destructive_fg_color {bg0};
@define-color success_color {green};
@define-color success_bg_color {green};
@define-color success_fg_color {bg0};
@define-color warning_color {yellow};
@define-color warning_bg_color {yellow};
@define-color warning_fg_color {bg0};
@define-color error_color {red};
@define-color error_bg_color {red};
@define-color error_fg_color {bg0};

@define-color window_bg_color {hex_to_rgba_css(bg1, 0.88)};
@define-color window_fg_color {fg0};
@define-color view_bg_color {hex_to_rgba_css(bg0, 0.82)};
@define-color view_fg_color {fg0};
@define-color headerbar_bg_color {hex_to_rgba_css(header_bg, 0.88)};
@define-color headerbar_fg_color {fg0};
@define-color headerbar_border_color {hex_to_rgba_css(border, 0.55)};
@define-color headerbar_backdrop_color {hex_to_rgba_css(bg0, 0.86)};
@define-color headerbar_shade_color rgba(0, 0, 0, 0.28);
@define-color card_bg_color {hex_to_rgba_css(card_bg, 0.78)};
@define-color card_fg_color {fg0};
@define-color card_shade_color rgba(0, 0, 0, 0.24);
@define-color dialog_bg_color {bg1};
@define-color dialog_fg_color {fg0};
@define-color popover_bg_color {hex_to_rgba_css(bg1, 0.94)};
@define-color popover_fg_color {fg0};
@define-color popover_shade_color rgba(0, 0, 0, 0.30);
@define-color sidebar_bg_color {hex_to_rgba_css(sidebar_bg, 0.80)};
@define-color sidebar_fg_color {fg0};
@define-color sidebar_backdrop_color {hex_to_rgba_css(bg0, 0.78)};
@define-color sidebar_shade_color rgba(0, 0, 0, 0.24);
@define-color secondary_sidebar_bg_color {hex_to_rgba_css(sidebar_bg, 0.78)};
@define-color secondary_sidebar_fg_color {fg0};
@define-color thumbnail_bg_color {bg2};
@define-color thumbnail_fg_color {fg0};
@define-color shade_color rgba(0, 0, 0, 0.30);

:root {{
  --accent-color: {acc};
  --accent-bg-color: {acc};
  --accent-fg-color: {bg0};
  --destructive-color: {red};
  --destructive-bg-color: {red};
  --destructive-fg-color: {bg0};
  --success-color: {green};
  --success-bg-color: {green};
  --success-fg-color: {bg0};
  --warning-color: {yellow};
  --warning-bg-color: {yellow};
  --warning-fg-color: {bg0};
  --error-color: {red};
  --error-bg-color: {red};
  --error-fg-color: {bg0};
  --window-bg-color: {hex_to_rgba_css(bg1, 0.88)};
  --window-fg-color: {fg0};
  --view-bg-color: {hex_to_rgba_css(bg0, 0.82)};
  --view-fg-color: {fg0};
  --headerbar-bg-color: {hex_to_rgba_css(header_bg, 0.88)};
  --headerbar-fg-color: {fg0};
  --headerbar-backdrop-color: {hex_to_rgba_css(bg0, 0.86)};
  --sidebar-bg-color: {hex_to_rgba_css(sidebar_bg, 0.80)};
  --sidebar-fg-color: {fg0};
  --sidebar-backdrop-color: {hex_to_rgba_css(bg0, 0.78)};
  --card-bg-color: {hex_to_rgba_css(card_bg, 0.78)};
  --card-fg-color: {fg0};
  --dialog-bg-color: {bg1};
  --dialog-fg-color: {fg0};
  --popover-bg-color: {hex_to_rgba_css(bg1, 0.94)};
  --popover-fg-color: {fg0};
  --secondary-sidebar-bg-color: {hex_to_rgba_css(sidebar_bg, 0.78)};
  --secondary-sidebar-fg-color: {fg0};
}}

/* Subtle Apple Liquid Glass polish for Nautilus */
window.nautilus-window {{
  background-color: {hex_to_rgba_css(bg1, 0.86)};
}}

window.nautilus-window .navigation-sidebar row:selected {{
  background-color: {hex_to_rgba_css(acc, 0.24)};
  color: {fg0};
}}

window.nautilus-window .nautilus-path-bar {{
  background-color: {hex_to_rgba_css(bg2, 0.65)};
  border: 1px solid {hex_to_rgba_css(border, 0.45)};
}}

window.nautilus-window gridview > child:selected,
window.nautilus-window columnview > listview > row:selected {{
  background-color: {hex_to_rgba_css(acc, 0.28)};
  color: {fg0};
}}

window.nautilus-window .dim-label {{
  color: {fg1};
}}
"""

    gtk3_content = f"""/* Auto-generated by theme-apply.py — do not edit manually */
/* GTK3 dynamic theme overrides (adw-gtk3-dark & GTK3 apps) */
@define-color accent_color {acc};
@define-color accent_bg_color {acc};
@define-color accent_fg_color {bg0};
@define-color destructive_color {red};
@define-color destructive_bg_color {red};
@define-color destructive_fg_color {bg0};
@define-color success_color {green};
@define-color success_bg_color {green};
@define-color success_fg_color {bg0};
@define-color warning_color {yellow};
@define-color warning_bg_color {yellow};
@define-color warning_fg_color {bg0};
@define-color error_color {red};
@define-color error_bg_color {red};
@define-color error_fg_color {bg0};

@define-color window_bg_color {bg1};
@define-color window_fg_color {fg0};
@define-color view_bg_color {bg0};
@define-color view_fg_color {fg0};
@define-color headerbar_bg_color {header_bg};
@define-color headerbar_fg_color {fg0};
@define-color headerbar_border_color {border};
@define-color headerbar_backdrop_color {bg0};
@define-color card_bg_color {card_bg};
@define-color card_fg_color {fg0};
@define-color dialog_bg_color {bg1};
@define-color dialog_fg_color {fg0};
@define-color popover_bg_color {bg2};
@define-color popover_fg_color {fg0};
@define-color sidebar_bg_color {sidebar_bg};
@define-color sidebar_fg_color {fg0};
@define-color sidebar_backdrop_color {bg0};
@define-color secondary_sidebar_bg_color {sidebar_bg};
@define-color secondary_sidebar_fg_color {fg0};
@define-color theme_selected_bg_color {acc};
@define-color theme_selected_fg_color {bg0};
@define-color link_color {acc2};
"""

    _write_text_replacing_symlink(GTK4_CSS, gtk4_content)
    _write_text_replacing_symlink(GTK4_DARK_CSS, gtk4_content)
    _write_text_replacing_symlink(GTK3_CSS, gtk3_content)
    _write_text_replacing_symlink(GTK3_DARK_CSS, gtk3_content)


def write_qt_colors(palette: dict[str, str]) -> None:
    """Write Qt6CT palette + KDE kdeglobals so Dolphin and all Qt6 apps follow the active theme."""
    bg0 = palette["bg0"]
    bg1 = palette["bg1"]
    bg2 = palette["bg2"]
    fg0 = palette["fg0"]
    fg1 = palette["fg1"]
    acc = palette["accent"]
    acc2 = palette["accent2"]
    green = palette["green"]
    yellow = palette["yellow"]
    red = palette["red"]
    border = palette["border"]

    light = blend_hex(bg2, fg0, 0.22)
    midlight = blend_hex(bg2, border, 0.50)
    dark = blend_hex(bg0, "#000000", 0.30)
    shadow = blend_hex(bg0, "#000000", 0.55)
    disabled_fg = blend_hex(fg1, bg1, 0.45)
    inactive_hl = blend_hex(acc, bg2, 0.45)
    alt_base = blend_hex(bg0, bg1, 0.55)

    # Qt6 QPalette::ColorRole indices 0..20
    active_roles = [
        hex_to_qt_argb(fg0),          # 0  WindowText
        hex_to_qt_argb(bg2),          # 1  Button
        hex_to_qt_argb(light),        # 2  Light
        hex_to_qt_argb(midlight),     # 3  Midlight
        hex_to_qt_argb(dark),         # 4  Dark
        hex_to_qt_argb(border),       # 5  Mid
        hex_to_qt_argb(fg0),          # 6  Text
        hex_to_qt_argb("#ffffff"),    # 7  BrightText
        hex_to_qt_argb(fg0),          # 8  ButtonText
        hex_to_qt_argb(bg0),          # 9  Base
        hex_to_qt_argb(bg1),          # 10 Window
        hex_to_qt_argb(shadow),       # 11 Shadow
        hex_to_qt_argb(acc),          # 12 Highlight
        hex_to_qt_argb(bg0),          # 13 HighlightedText
        hex_to_qt_argb(acc2),         # 14 Link
        hex_to_qt_argb(acc),          # 15 LinkVisited
        hex_to_qt_argb(alt_base),     # 16 AlternateBase
        hex_to_qt_argb(fg0),          # 17 NoRole
        hex_to_qt_argb(bg2),          # 18 ToolTipBase
        hex_to_qt_argb(fg0),          # 19 ToolTipText
        hex_to_qt_argb(fg1, "88"),    # 20 PlaceholderText
    ]
    disabled_roles = list(active_roles)
    disabled_roles[0] = hex_to_qt_argb(disabled_fg)
    disabled_roles[6] = hex_to_qt_argb(disabled_fg)
    disabled_roles[8] = hex_to_qt_argb(disabled_fg)
    disabled_roles[12] = hex_to_qt_argb(bg2)
    disabled_roles[13] = hex_to_qt_argb(disabled_fg)

    inactive_roles = list(active_roles)
    inactive_roles[12] = hex_to_qt_argb(inactive_hl)
    inactive_roles[13] = hex_to_qt_argb(fg0)

    qt6ct_color_content = (
        "[ColorScheme]\n"
        f"active_colors={', '.join(active_roles)}\n"
        f"disabled_colors={', '.join(disabled_roles)}\n"
        f"inactive_colors={', '.join(inactive_roles)}\n"
    )
    QT6CT_COLORS.parent.mkdir(parents=True, exist_ok=True)
    QT6CT_COLORS.write_text(qt6ct_color_content, encoding="utf-8")

    qt6ct_conf_content = f"""[Appearance]
color_scheme_path={QT6CT_COLORS}
custom_palette=true
icon_theme=breeze-dark
standard_dialogs=default
style=Fusion

[Fonts]
fixed="MesloLGS Nerd Font,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"
general="Adwaita Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"

[Interface]
activate_item_on_single_click=1
buttonbox_layout=0
cursor_flash_time=1000
dialog_buttons_have_icons=1
double_click_interval=400
gui_effects=@Invalid()
keyboard_scheme=2
menus_have_icons=true
show_shortcuts_in_context_menus=true
stylesheets=@Invalid()
toolbutton_style=4
underline_shortcut=1
wheel_scroll_lines=3
"""
    QT6CT_CONF.parent.mkdir(parents=True, exist_ok=True)
    QT6CT_CONF.write_text(qt6ct_conf_content, encoding="utf-8")

    # Also write ~/.config/kdeglobals so Dolphin's KColorScheme panels/sidebars match seamlessly
    c_bg0 = hex_to_rgb_triplet(bg0)
    c_bg1 = hex_to_rgb_triplet(bg1)
    c_bg2 = hex_to_rgb_triplet(bg2)
    c_fg0 = hex_to_rgb_triplet(fg0)
    c_fg1 = hex_to_rgb_triplet(fg1)
    c_acc = hex_to_rgb_triplet(acc)
    c_acc2 = hex_to_rgb_triplet(acc2)
    c_green = hex_to_rgb_triplet(green)
    c_yellow = hex_to_rgb_triplet(yellow)
    c_red = hex_to_rgb_triplet(red)
    c_alt = hex_to_rgb_triplet(alt_base)

    kdeglobals_content = f"""# Auto-generated by theme-apply.py — do not edit manually
[General]
ColorScheme=DynamicTheme
Name=DynamicTheme
shadeSortColumn=true

[Icons]
Theme=breeze-dark

[KDE]
widgetStyle=Fusion

[Colors:View]
BackgroundAlternate={c_alt}
BackgroundNormal={c_bg0}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg0}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[Colors:Window]
BackgroundAlternate={c_bg2}
BackgroundNormal={c_bg1}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg0}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[Colors:Button]
BackgroundAlternate={c_bg1}
BackgroundNormal={c_bg2}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg0}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[Colors:Selection]
BackgroundAlternate={c_acc2}
BackgroundNormal={c_acc}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_bg0}
ForegroundInactive={c_fg0}
ForegroundLink={c_bg0}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_bg0}
ForegroundPositive={c_green}
ForegroundVisited={c_bg0}

[Colors:Tooltip]
BackgroundAlternate={c_bg1}
BackgroundNormal={c_bg2}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg0}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[Colors:Header]
BackgroundAlternate={c_bg1}
BackgroundNormal={c_bg1}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg0}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[Colors:Header][Inactive]
BackgroundAlternate={c_bg0}
BackgroundNormal={c_bg0}
DecorationFocus={c_acc}
DecorationHover={c_acc2}
ForegroundActive={c_acc}
ForegroundInactive={c_fg1}
ForegroundLink={c_acc2}
ForegroundNegative={c_red}
ForegroundNeutral={c_yellow}
ForegroundNormal={c_fg1}
ForegroundPositive={c_green}
ForegroundVisited={c_acc}

[WM]
activeBackground={c_bg1}
activeBlend={c_fg0}
activeForeground={c_fg0}
inactiveBackground={c_bg0}
inactiveBlend={c_fg1}
inactiveForeground={c_fg1}
"""
    KDEGLOBALS.write_text(kdeglobals_content, encoding="utf-8")


def emit_island_event(label: str, icon: str = "󰏘", duration: float = 3.5) -> None:
    try:
        payload = {
            "icon": icon,
            "text": label,
            "expires": time.time() + duration,
        }
        ISLAND_EVENT_FILE.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass


def _hypr_env() -> dict[str, str]:
    env = os.environ.copy()
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        runtime = env.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        hypr_dir = Path(runtime) / "hypr"
        if hypr_dir.is_dir():
            socks = sorted(
                hypr_dir.glob("*/.socket.sock"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if socks:
                env["HYPRLAND_INSTANCE_SIGNATURE"] = socks[0].parent.name
    return env


def reload_components(palette: dict[str, str], silent: bool = False) -> None:
    # 1. Waybar + Media Card seamless CSS hot-reload
    subprocess.run(["pkill", "-SIGUSR2", "-x", "waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid_file = Path("/tmp/waybar_media_card.pid")
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, 12)  # SIGUSR2
        except Exception:
            pass

    # 2. SwayNC live CSS reload
    swaync_client = shutil.which("swaync-client")
    if swaync_client:
        subprocess.run([swaync_client, "--reload-css"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 3. Hyprland live window border + shadow color update (native Lua eval, with config-only reload fallback)
    hyprctl = shutil.which("hyprctl")
    if hyprctl:
        env = _hypr_env()
        c1 = hex_to_hypr_rgba(palette["accent"], "ee")
        c2 = hex_to_hypr_rgba(palette["accent2"], "ee")
        inactive = hex_to_hypr_rgba(palette["border"], "88")
        shadow_active, shadow_inactive = compute_hypr_shadow_colors(palette)
        lua_code = (
            "hl.config({"
            f'general={{col={{active_border={{colors={{"{c1}","{c2}"}},angle=45}},inactive_border="{inactive}"}}}},'
            f'decoration={{shadow={{range=8,color="{shadow_active}",color_inactive="{shadow_inactive}"}}}}'
            "})"
        )
        res = subprocess.run(
            [hyprctl, "eval", lua_code],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode != 0:
            subprocess.run(
                [hyprctl, "reload", "config-only"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    if not silent:
        pass


def apply_palette(
    palette: dict[str, str],
    theme_id: str,
    theme_label: str,
    wallpaper_path: Path | None = None,
    do_set_wallpaper: bool = False,
    notify: bool = True,
) -> None:
    merged = dict(DEFAULT_PALETTE)
    merged.update(palette)

    if do_set_wallpaper and wallpaper_path and wallpaper_path.exists():
        set_wallpaper(wallpaper_path)

    write_waybar_colors(merged)
    write_rofi_colors(merged)
    write_swaync_colors(merged)
    write_hypr_colors(merged)
    write_gtk_colors(merged)
    write_qt_colors(merged)

    state = load_state()
    state["active_theme"] = theme_id
    state["palette"] = merged
    if wallpaper_path:
        state["active_wallpaper"] = str(wallpaper_path)
        state.setdefault("theme_wallpapers", {})[theme_id] = str(wallpaper_path)
    save_state(state)

    if notify:
        emit_island_event(f"Theme · {theme_label}")

    reload_components(merged)

    if notify:
        notify_bin = shutil.which("notify-send")
        if notify_bin:
            body = f"Applied {theme_label}"
            if wallpaper_path:
                body += f"\nWallpaper: {wallpaper_path.name}"
            subprocess.Popen(
                [notify_bin, "-a", "Theme Switcher", "-u", "low", "Theme Updated", body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def apply_theme(
    theme_id: str,
    wallpaper_override: Path | None = None,
    no_wallpaper: bool = False,
    notify: bool = True,
) -> int:
    theme = find_theme(theme_id)
    if theme is None:
        print(f"Theme not found: {theme_id}", file=sys.stderr)
        return 1

    state = load_state()
    chosen_wp: Path | None = None if no_wallpaper else wallpaper_override
    wallpapers: list[Path] = theme["wallpapers"]

    if not no_wallpaper and chosen_wp is None and wallpapers:
        saved_wp_str = state.get("theme_wallpapers", {}).get(theme_id, "")
        saved_wp = Path(saved_wp_str) if saved_wp_str else None
        if saved_wp and saved_wp in wallpapers:
            chosen_wp = saved_wp
        else:
            chosen_wp = wallpapers[0]

    # Decide palette source
    use_dynamic = theme["mode"] == "dynamic" or theme["dynamic_from_wallpaper"] or not theme["palette"]
    if use_dynamic:
        source_img = chosen_wp or (
            Path(state["active_wallpaper"]) if state.get("active_wallpaper") else None
        ) or get_waypaper_current_wallpaper()
        palette = extract_palette_from_image(source_img) if source_img else dict(DEFAULT_PALETTE)
    else:
        palette = dict(theme["palette"])

    apply_palette(
        palette=palette,
        theme_id=theme_id,
        theme_label=theme["name"],
        wallpaper_path=chosen_wp,
        do_set_wallpaper=(not no_wallpaper) and (chosen_wp is not None),
        notify=notify,
    )
    return 0


def cycle_wallpaper(notify: bool = True) -> int:
    state = load_state()
    theme_id = state.get("active_theme", "catppuccin-mocha")
    theme = find_theme(theme_id)
    if theme is None:
        return 1

    wallpapers: list[Path] = theme["wallpapers"]
    if not wallpapers:
        notify_bin = shutil.which("notify-send")
        if notify_bin and notify:
            subprocess.Popen(
                [
                    notify_bin,
                    "-a",
                    "Theme Switcher",
                    "-u",
                    "low",
                    "No Wallpapers in Theme",
                    f"Drop images into {resolve_wallpaper_root() / theme_id}/",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return 0

    current_str = state.get("theme_wallpapers", {}).get(theme_id, state.get("active_wallpaper", ""))
    next_idx = 0
    for idx, wp in enumerate(wallpapers):
        if str(wp) == current_str:
            next_idx = (idx + 1) % len(wallpapers)
            break

    next_wp = wallpapers[next_idx]
    return apply_theme(theme_id, wallpaper_override=next_wp, notify=notify)


def apply_from_wallpaper(wp_path_str: str, notify: bool = True) -> int:
    wp_path = Path(os.path.expanduser(wp_path_str))
    if not wp_path.exists():
        print(f"Wallpaper not found: {wp_path}", file=sys.stderr)
        return 1
    palette = extract_palette_from_image(wp_path)
    apply_palette(
        palette=palette,
        theme_id="auto-wallpaper",
        theme_label=f"Auto · {wp_path.stem}",
        wallpaper_path=wp_path,
        do_set_wallpaper=False,  # Waypaper/caller already set the wallpaper
        notify=notify,
    )
    return 0


def restore_last(notify: bool = False) -> int:
    state = load_state()
    theme_id = state.get("active_theme", "catppuccin-mocha")
    wp_str = state.get("active_wallpaper", "")
    wp = Path(wp_str) if wp_str and Path(wp_str).exists() else None
    if theme_id == "auto-wallpaper" and wp:
        palette = extract_palette_from_image(wp)
        apply_palette(
            palette=palette,
            theme_id="auto-wallpaper",
            theme_label=f"Auto · {wp.stem}",
            wallpaper_path=wp,
            do_set_wallpaper=True,
            notify=notify,
        )
        return 0
    if find_theme(theme_id):
        return apply_theme(theme_id, wallpaper_override=wp, notify=notify)
    apply_palette(dict(DEFAULT_PALETTE), "catppuccin-mocha", "Catppuccin Mocha", notify=notify)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Dynamic Theme Switcher Engine")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--theme", help="Apply theme by folder id")
    group.add_argument("--from-wallpaper", help="Extract colors dynamically from a wallpaper path")
    group.add_argument("--extract-current", action="store_true", help="Extract colors from active Waypaper wallpaper")
    group.add_argument("--cycle-wallpaper", action="store_true", help="Cycle to next wallpaper in active theme")
    group.add_argument("--restore", action="store_true", help="Restore last saved theme & wallpaper")
    group.add_argument("--init-dirs", action="store_true", help="Create per-theme folders in Pictures/Wallpapers/themes")
    group.add_argument("--list-json", action="store_true", help="Print discovered themes as JSON (with preview icons)")
    group.add_argument("--list-wallpapers-json", metavar="THEME_ID", help="Print wallpapers & thumbnails for a theme as JSON")
    group.add_argument("--prewarm-thumbs", action="store_true", help="Pre-generate cached thumbnails for all themes")
    parser.add_argument("--wallpaper", help="Specific wallpaper path to apply with --theme")
    parser.add_argument("--no-wallpaper", action="store_true", help="Apply theme palette only without changing wallpaper")
    parser.add_argument("--no-notify", action="store_true", help="Suppress desktop notifications")
    args = parser.parse_args()

    notify = not args.no_notify

    if args.list_json:
        state = load_state()
        active = state.get("active_theme", "")
        themes = discover_themes()
        # Pre-generate list-view thumbnails in parallel for instant menu display
        preview_targets: list[Path] = []
        for t in themes:
            if t["wallpapers"]:
                saved_str = state.get("theme_wallpapers", {}).get(t["id"], "")
                chosen = Path(saved_str) if saved_str and Path(saved_str) in t["wallpapers"] else t["wallpapers"][0]
                preview_targets.append(chosen)
        thumbs_map = ensure_thumbnails_parallel(preview_targets, size=96, radius=18)
        rect_map = ensure_rect_thumbnails_parallel(preview_targets, width=440, height=248)

        out = []
        for t in themes:
            if t["wallpapers"]:
                saved_str = state.get("theme_wallpapers", {}).get(t["id"], "")
                chosen = Path(saved_str) if saved_str and Path(saved_str) in t["wallpapers"] else t["wallpapers"][0]
                preview_icon = thumbs_map.get(chosen, "")
                preview_rect = rect_map.get(chosen, "")
            else:
                preview_icon = ensure_swatch_icon(t["id"], t.get("palette"), size=96, radius=18)
                preview_rect = ensure_rect_swatch(t["id"], t.get("palette"), width=440, height=248)
            out.append(
                {
                    "id": t["id"],
                    "name": t["name"],
                    "icon": t["icon"],
                    "mode": t["mode"],
                    "wallpaper_count": len(t["wallpapers"]),
                    "active": t["id"] == active,
                    "preview_icon": preview_icon,
                    "preview_rect": preview_rect,
                    "palette": t.get("palette"),
                }
            )
        print(json.dumps(out, indent=2))
        return 0

    if args.list_wallpapers_json:
        theme = find_theme(args.list_wallpapers_json)
        if theme is None:
            print(f"Theme not found: {args.list_wallpapers_json}", file=sys.stderr)
            return 1
        state = load_state()
        active_theme = state.get("active_theme", "")
        active_wp = state.get("active_wallpaper", "")
        theme_saved_wp = state.get("theme_wallpapers", {}).get(theme["id"], "")
        wallpapers: list[Path] = theme["wallpapers"]
        thumbs_map = ensure_thumbnails_parallel(wallpapers, size=256, radius=22)
        rect_map = ensure_rect_thumbnails_parallel(wallpapers, width=440, height=248)

        items = []
        for wp in wallpapers:
            wp_str = str(wp)
            is_active = (wp_str == active_wp and theme["id"] == active_theme) or (
                not active_wp and wp_str == theme_saved_wp
            )
            items.append(
                {
                    "path": wp_str,
                    "filename": wp.name,
                    "name": pretty_wallpaper_name(wp),
                    "thumb": thumbs_map.get(wp, wp_str),
                    "thumb_rect": rect_map.get(wp, wp_str),
                    "active": is_active,
                    "last_used": wp_str == theme_saved_wp,
                }
            )

        payload = {
            "id": theme["id"],
            "name": theme["name"],
            "icon": theme["icon"],
            "mode": theme["mode"],
            "active": theme["id"] == active_theme,
            "wallpapers": items,
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.prewarm_thumbs:
        themes = discover_themes()
        state = load_state()
        all_wps: list[Path] = []
        list_wps: list[Path] = []
        for t in themes:
            all_wps.extend(t["wallpapers"])
            if t["wallpapers"]:
                saved_str = state.get("theme_wallpapers", {}).get(t["id"], "")
                chosen = Path(saved_str) if saved_str and Path(saved_str) in t["wallpapers"] else t["wallpapers"][0]
                list_wps.append(chosen)
            else:
                ensure_swatch_icon(t["id"], t.get("palette"), size=96, radius=18)
                ensure_rect_swatch(t["id"], t.get("palette"), width=440, height=248)
        ensure_thumbnails_parallel(list_wps, size=96, radius=18)
        ensure_thumbnails_parallel(all_wps, size=256, radius=22)
        ensure_rect_thumbnails_parallel(all_wps, width=440, height=248)
        print(f"Prewarmed thumbnails for {len(themes)} themes ({len(all_wps)} wallpapers).")
        return 0

    if args.theme:
        wp_override = Path(os.path.expanduser(args.wallpaper)) if args.wallpaper else None
        return apply_theme(
            args.theme,
            wallpaper_override=wp_override,
            no_wallpaper=args.no_wallpaper,
            notify=notify,
        )
    if args.from_wallpaper:
        return apply_from_wallpaper(args.from_wallpaper, notify=notify)
    if args.extract_current:
        wp = get_waypaper_current_wallpaper()
        if wp and wp.exists():
            return apply_from_wallpaper(str(wp), notify=notify)
        state = load_state()
        saved = state.get("active_wallpaper", "")
        if saved and Path(saved).exists():
            return apply_from_wallpaper(saved, notify=notify)
        print("No active wallpaper found to extract colors from.", file=sys.stderr)
        return 1
    if args.cycle_wallpaper:
        return cycle_wallpaper(notify=notify)
    if args.init_dirs:
        dirs = init_wallpaper_dirs()
        for d in dirs:
            print(d)
        return 0
    if args.restore:
        return restore_last(notify=notify)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
