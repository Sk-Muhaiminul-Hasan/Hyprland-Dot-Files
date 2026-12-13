#!/usr/bin/env python3
"""
Apple Liquid Glass Horizontal Carousel Theme & Wallpaper Switcher.

Features:
  - Smooth 60 FPS left-to-right horizontal slider for BOTH Themes and Wallpapers
  - Rectangular 16:9 previews with an enlarged, elevated center card flanked by
    smaller left/right cards and peeking edge cards
  - Two-step workflow inside a single frosted-glass overlay:
      Step 1: Themes Carousel  -> Enter/Click center opens its Wallpapers Carousel
      Step 2: Wallpapers Carousel -> Enter/Click center applies Theme + Wallpaper
  - Live search filtering, scroll-wheel sliding, single-instance SUPER+T toggle,
    and automatic Apple Liquid Glass palette syncing with state.json.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

# gtk-layer-shell MUST be preloaded before libwayland-client (loaded by GTK3).
_LAYER_SHELL_SO = "/usr/lib/libgtk-layer-shell.so"
if (
    "--check" not in sys.argv
    and Path(_LAYER_SHELL_SO).exists()
    and _LAYER_SHELL_SO not in os.environ.get("LD_PRELOAD", "")
):
    _env = os.environ.copy()
    _prev = _env.get("LD_PRELOAD", "").strip()
    _env["LD_PRELOAD"] = f"{_LAYER_SHELL_SO}:{_prev}" if _prev else _LAYER_SHELL_SO
    os.execvpe(sys.executable, [sys.executable, *sys.argv], _env)

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell

SCRIPTS_DIR = Path(__file__).resolve().parent
APPLY_SCRIPT = SCRIPTS_DIR / "theme-apply.py"
STATE_FILE = Path.home() / ".config" / "themes" / "state.json"
PID_FILE = Path("/tmp/theme_switcher_carousel.pid")

DEFAULT_PALETTE = {
    "bg0": "#11111b",
    "bg1": "#1e1e2e",
    "bg2": "#313244",
    "fg0": "#f5f7ff",
    "fg1": "#b8c0d9",
    "accent": "#cba6f7",
    "accent2": "#89b4fa",
    "green": "#a6e3a1",
    "yellow": "#f9e2af",
    "red": "#f38ba8",
    "border": "#45475a",
}


def _load_engine():
    spec = importlib.util.spec_from_file_location("theme_apply_engine", str(APPLY_SCRIPT))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ENGINE = _load_engine()


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.strip().lstrip("#")[:6]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hex_to_rgb_f(hex_str: str) -> tuple[float, float, float]:
    r, g, b = hex_to_rgb(hex_str)
    return r / 255.0, g / 255.0, b / 255.0


def rgba_str(rgb: tuple[int, int, int], alpha: float) -> str:
    return f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {alpha:.2f})"


def load_palette() -> dict[str, str]:
    pal = dict(DEFAULT_PALETTE)
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data.get("palette"), dict):
                pal.update(data["palette"])
        except Exception:
            pass
    return pal


def rounded_rect_path(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def ellipsize_cairo(cr: cairo.Context, text: str, max_width: float) -> str:
    if not text:
        return ""
    if cr.text_extents(text).width <= max_width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if cr.text_extents(text[:mid] + ell).width <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo > 0 else ell


def build_css(palette: dict[str, str]) -> str:
    r1, g1, b1 = hex_to_rgb(palette["bg1"])
    r2, g2, b2 = hex_to_rgb(palette["bg2"])
    ra, ga, ba = hex_to_rgb(palette["accent"])
    tint = (
        int(r2 * 0.68 + ra * 0.16 + 255 * 0.16),
        int(g2 * 0.68 + ga * 0.16 + 255 * 0.16),
        int(b2 * 0.68 + ba * 0.16 + 255 * 0.16),
    )

    return f"""
window,
window.background {{
    background-color: transparent;
    background-image: none;
}}

.glass-shell {{
    background-color: transparent;
    background-image: linear-gradient(
        160deg,
        rgba(255, 255, 255, 0.24) 0%,
        {rgba_str(tint, 0.36)} 42%,
        {rgba_str((r1, g1, b1), 0.50)} 100%
    );
    border: 1px solid rgba(255, 255, 255, 0.26);
    border-top-color: rgba(255, 255, 255, 0.48);
    border-radius: 26px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.38);
    padding: 16px 20px 14px 20px;
    font-family: "MesloLGS Nerd Font", "Adwaita Sans", "Noto Sans", sans-serif;
    color: {palette['fg0']};
}}

.header-title {{
    font-size: 15px;
    font-weight: 700;
    color: #ffffff;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
}}

.counter-pill {{
    background-color: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 999px;
    padding: 3px 11px;
    font-size: 11px;
    font-weight: 700;
    color: {palette['fg0']};
}}

.search-entry {{
    background-color: rgba(0, 0, 0, 0.24);
    background-image: none;
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 999px;
    padding: 5px 14px;
    min-width: 280px;
    min-height: 28px;
    color: #ffffff;
    caret-color: {palette['accent']};
    font-size: 12px;
    box-shadow: none;
}}

.search-entry:focus {{
    border-color: {palette['accent']};
    background-color: rgba(0, 0, 0, 0.34);
}}

.glass-btn {{
    background-color: rgba(255, 255, 255, 0.13);
    background-image: none;
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 999px;
    padding: 4px 12px;
    min-height: 26px;
    font-size: 11.5px;
    font-weight: 600;
    color: {palette['fg0']};
    box-shadow: none;
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.35);
}}

.glass-btn:hover {{
    background-color: {rgba_str((ra, ga, ba), 0.32)};
    border-color: {palette['accent']};
    color: #ffffff;
}}

.back-btn {{
    background-color: {rgba_str((ra, ga, ba), 0.24)};
    border-color: {rgba_str((ra, ga, ba), 0.52)};
    color: #ffffff;
}}

.close-btn {{
    min-width: 28px;
    min-height: 28px;
    padding: 2px 8px;
    font-size: 12px;
}}

.hint-label {{
    font-size: 11px;
    font-weight: 500;
    color: {palette['fg1']};
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}
"""


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def card_metrics(offset: float) -> tuple[float, float, float, float, float]:
    """
    Map signed item offset (idx - scroll_pos) to:
      (dx, width, height, alpha, dim)
    Center card (offset=0) is largest; left & right cards are smaller;
    far-left & far-right cards peek smoothly from the edges.
    """
    sign = 1.0 if offset >= 0 else -1.0
    d = abs(offset)

    if d <= 1.0:
        t = d
        # Smooth ease so the center card feels prominently scaled
        dx = sign * lerp(0.0, 362.0, t)
        w = lerp(412.0, 286.0, t)
        h = lerp(232.0, 161.0, t)
        alpha = lerp(1.00, 0.88, t)
        dim = lerp(0.00, 0.22, t)
    elif d <= 2.0:
        t = d - 1.0
        dx = sign * lerp(362.0, 616.0, t)
        w = lerp(286.0, 198.0, t)
        h = lerp(161.0, 111.0, t)
        alpha = lerp(0.88, 0.42, t)
        dim = lerp(0.22, 0.44, t)
    else:
        t = min(1.0, d - 2.0)
        dx = sign * lerp(616.0, 810.0, t)
        w = lerp(198.0, 140.0, t)
        h = lerp(111.0, 79.0, t)
        alpha = lerp(0.42, 0.0, t)
        dim = 0.55

    return dx, w, h, alpha, dim


class CarouselStage(Gtk.DrawingArea):
    """60 FPS Cairo horizontal coverflow-style slider with rectangular previews."""

    def __init__(self, palette: dict[str, str], on_activate, on_selection_change) -> None:
        super().__init__()
        self.palette = palette
        self.on_activate = on_activate
        self.on_selection_change = on_selection_change

        self.set_size_request(1120, 294)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.items: list[dict[str, Any]] = []
        self.target_idx: int = 0
        self.scroll_pos: float = 0.0
        self.anim_timer_id: int | None = None

        self.hovered_card_idx: int | None = None
        self.hovered_arrow: str | None = None  # "left" | "right" | None
        self._hit_boxes: list[tuple[int, float, float, float, float]] = []

        # Async thumbnail surface cache
        self._surfaces: dict[str, cairo.ImageSurface] = {}
        self._loading: set[str] = set()
        self._lock = threading.Lock()
        self._loader_epoch = 0

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_button_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("leave-notify-event", self._on_leave)
        self.connect("scroll-event", self._on_scroll)

        self._scroll_accum = 0.0

    def set_items(self, items: list[dict[str, Any]], selected_idx: int = 0, snap: bool = True) -> None:
        self.items = items
        if items:
            self.target_idx = max(0, min(selected_idx, len(items) - 1))
        else:
            self.target_idx = 0
        if snap:
            self.scroll_pos = float(self.target_idx)
        else:
            self._ensure_animating()
        self.hovered_card_idx = None
        self._loader_epoch += 1
        self._prefetch_around(self.target_idx)
        self.on_selection_change(self.target_idx, len(self.items))
        self.queue_draw()

    def slide_by(self, delta: int) -> None:
        if not self.items:
            return
        new_idx = max(0, min(len(self.items) - 1, self.target_idx + delta))
        if new_idx != self.target_idx:
            self.target_idx = new_idx
            self._prefetch_around(self.target_idx)
            self._ensure_animating()
            self.on_selection_change(self.target_idx, len(self.items))

    def slide_to(self, idx: int) -> None:
        if not self.items:
            return
        idx = max(0, min(len(self.items) - 1, idx))
        if idx != self.target_idx:
            self.target_idx = idx
            self._prefetch_around(self.target_idx)
            self._ensure_animating()
            self.on_selection_change(self.target_idx, len(self.items))

    def current_item(self) -> dict[str, Any] | None:
        if 0 <= self.target_idx < len(self.items):
            return self.items[self.target_idx]
        return None

    def _ensure_animating(self) -> None:
        if self.anim_timer_id is None:
            self.anim_timer_id = GLib.timeout_add(16, self._on_anim_tick)

    def _on_anim_tick(self) -> bool:
        diff = float(self.target_idx) - self.scroll_pos
        if abs(diff) < 0.004:
            self.scroll_pos = float(self.target_idx)
            self.anim_timer_id = None
            self.queue_draw()
            return False
        self.scroll_pos += diff * 0.24
        self.queue_draw()
        return True

    def _prefetch_around(self, center: int) -> None:
        if not self.items:
            return
        # Prioritize center, then ±1, ±2, ±3, ±4, ±5
        order: list[int] = [center]
        for step in range(1, 7):
            if center - step >= 0:
                order.append(center - step)
            if center + step < len(self.items):
                order.append(center + step)

        to_load: list[str] = []
        with self._lock:
            for idx in order:
                path = self.items[idx].get("preview_path", "")
                if path and path not in self._surfaces and path not in self._loading:
                    self._loading.add(path)
                    to_load.append(path)

        if not to_load:
            return

        epoch = self._loader_epoch

        def worker(paths: list[str]) -> None:
            for p in paths:
                if epoch != self._loader_epoch:
                    with self._lock:
                        self._loading.discard(p)
                    continue
                surf = self._decode_surface(p)
                with self._lock:
                    self._loading.discard(p)
                    if surf is not None:
                        self._surfaces[p] = surf
                GLib.idle_add(self.queue_draw)

        threading.Thread(target=worker, args=(to_load,), daemon=True).start()

    @staticmethod
    def _decode_surface(path: str) -> cairo.ImageSurface | None:
        try:
            if not path or not os.path.exists(path):
                return None
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
            if pixbuf is None:
                return None
            return Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)
        except Exception:
            return None

    def _get_surface(self, path: str) -> cairo.ImageSurface | None:
        if not path:
            return None
        with self._lock:
            return self._surfaces.get(path)

    def _arrow_hit(self, x: float, y: float) -> str | None:
        alloc = self.get_allocation()
        w, h = alloc.width, alloc.height
        cy = h * 0.48
        if abs(y - cy) <= 32:
            if 8 <= x <= 54 and self.target_idx > 0:
                return "left"
            if (w - 54) <= x <= (w - 8) and self.target_idx < len(self.items) - 1:
                return "right"
        return None

    def _card_hit(self, x: float, y: float) -> int | None:
        # _hit_boxes is ordered back-to-front, so check front-to-back
        for idx, rx, ry, rw, rh in reversed(self._hit_boxes):
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return idx
        return None

    def _on_motion(self, _widget, event) -> bool:
        arrow = self._arrow_hit(event.x, event.y)
        card = None if arrow else self._card_hit(event.x, event.y)
        if arrow != self.hovered_arrow or card != self.hovered_card_idx:
            self.hovered_arrow = arrow
            self.hovered_card_idx = card
            win = self.get_window()
            if win is not None:
                cursor_name = "pointer" if (arrow is not None or card is not None) else "default"
                win.set_cursor(Gdk.Cursor.new_from_name(self.get_display(), cursor_name))
            self.queue_draw()
        return False

    def _on_leave(self, _widget, _event) -> bool:
        if self.hovered_arrow is not None or self.hovered_card_idx is not None:
            self.hovered_arrow = None
            self.hovered_card_idx = None
            self.queue_draw()
        return False

    def _on_button_press(self, _widget, event) -> bool:
        if event.button != 1:
            return False
        arrow = self._arrow_hit(event.x, event.y)
        if arrow == "left":
            self.slide_by(-1)
            return True
        if arrow == "right":
            self.slide_by(1)
            return True
        card_idx = self._card_hit(event.x, event.y)
        if card_idx is not None:
            if card_idx == self.target_idx:
                self.on_activate(quick=bool(event.state & Gdk.ModifierType.SHIFT_MASK))
            else:
                self.slide_to(card_idx)
            return True
        return False

    def _on_scroll(self, _widget, event) -> bool:
        if not self.items:
            return False
        direction = event.direction
        if direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.LEFT):
            self.slide_by(-1)
            return True
        if direction in (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.RIGHT):
            self.slide_by(1)
            return True
        if direction == Gdk.ScrollDirection.SMOOTH:
            ok, dx, dy = event.get_scroll_deltas()
            if ok:
                delta = dx if abs(dx) > abs(dy) else dy
                self._scroll_accum += delta
                if self._scroll_accum >= 0.65:
                    self._scroll_accum = 0.0
                    self.slide_by(1)
                elif self._scroll_accum <= -0.65:
                    self._scroll_accum = 0.0
                    self.slide_by(-1)
                return True
        return False

    def _draw_card(
        self,
        cr: cairo.Context,
        item: dict[str, Any],
        idx: int,
        cx: float,
        cy: float,
        offset: float,
    ) -> None:
        dx, w, h, alpha, dim = card_metrics(offset)
        if alpha <= 0.02:
            return

        x = cx + dx - w / 2.0
        y = cy - h / 2.0
        is_center = abs(offset) < 0.35
        scale = w / 412.0
        radius = 16.0 * scale

        # Record clickable hit box (for visible primary & side cards)
        if abs(offset) <= 1.45:
            self._hit_boxes.append((idx, x, y, w, h))

        acc_r, acc_g, acc_b = hex_to_rgb_f(self.palette["accent"])
        acc2_r, acc2_g, acc2_b = hex_to_rgb_f(self.palette["accent2"])
        bg1_r, bg1_g, bg1_b = hex_to_rgb_f(self.palette["bg1"])
        bg2_r, bg2_g, bg2_b = hex_to_rgb_f(self.palette["bg2"])

        cr.save()

        # Soft layered drop shadow behind center / side cards
        shadow_alpha = (0.42 if is_center else 0.24) * alpha
        for step, spread, oy in ((1, 10 * scale, 9 * scale), (2, 4 * scale, 4 * scale)):
            rounded_rect_path(cr, x - spread * 0.4, y + oy, w + spread * 0.8, h + spread * 0.3, radius + 3)
            cr.set_source_rgba(0.0, 0.0, 0.0, shadow_alpha * (0.45 if step == 1 else 0.65))
            cr.fill()

        # Clip to rounded rectangular preview card
        rounded_rect_path(cr, x, y, w, h, radius)
        cr.save()
        cr.clip()

        # Draw preview image or placeholder surface
        surf = self._get_surface(item.get("preview_path", ""))
        if surf is not None:
            sw = max(1, surf.get_width())
            sh = max(1, surf.get_height())
            sx = w / sw
            sy = h / sh
            s_fit = max(sx, sy)
            ox = x + (w - sw * s_fit) / 2.0
            oy = y + (h - sh * s_fit) / 2.0

            cr.save()
            cr.translate(ox, oy)
            cr.scale(s_fit, s_fit)
            cr.set_source_surface(surf, 0, 0)
            pat = cr.get_source()
            pat.set_filter(cairo.FILTER_GOOD)
            cr.paint_with_alpha(alpha)
            cr.restore()
        else:
            grad = cairo.LinearGradient(x, y, x + w, y + h)
            grad.add_color_stop_rgba(0.0, bg2_r, bg2_g, bg2_b, 0.85 * alpha)
            grad.add_color_stop_rgba(1.0, bg1_r, bg1_g, bg1_b, 0.92 * alpha)
            cr.set_source(grad)
            cr.paint()

        # Dim non-center cards slightly so center pops unmistakably
        if dim > 0.005:
            hover_boost = 0.09 if self.hovered_card_idx == idx else 0.0
            cr.set_source_rgba(0.03, 0.04, 0.07, max(0.0, dim - hover_boost) * alpha)
            cr.rectangle(x, y, w, h)
            cr.fill()

        # Bottom glass scrim for readable title/subtitle overlay
        scrim_h = h * (0.42 if is_center else 0.44)
        scrim = cairo.LinearGradient(x, y + h - scrim_h, x, y + h)
        scrim.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
        scrim.add_color_stop_rgba(0.55, 0.04, 0.05, 0.09, 0.56 * alpha)
        scrim.add_color_stop_rgba(1.0, 0.04, 0.05, 0.09, 0.86 * alpha)
        cr.set_source(scrim)
        cr.rectangle(x, y + h - scrim_h, w, scrim_h)
        cr.fill()

        # Top specular glass sheen
        sheen = cairo.LinearGradient(x, y, x, y + h * 0.24)
        sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, (0.20 if is_center else 0.11) * alpha)
        sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(sheen)
        cr.rectangle(x, y, w, h * 0.24)
        cr.fill()

        # Top-right Active badge
        if item.get("active") and abs(offset) < 1.5:
            badge_text = "● Active"
            cr.select_font_face("MesloLGS Nerd Font", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(10.5 * scale)
            ext = cr.text_extents(badge_text)
            pad_x = 9.0 * scale
            pad_y = 4.0 * scale
            bw = ext.width + pad_x * 2.0
            bh = ext.height + pad_y * 2.0
            bx = x + w - bw - 12.0 * scale
            by = y + 11.0 * scale
            rounded_rect_path(cr, bx, by, bw, bh, bh / 2.0)
            cr.set_source_rgba(acc_r, acc_g, acc_b, 0.90 * alpha)
            cr.fill()
            cr.set_source_rgba(bg1_r, bg1_g, bg1_b, alpha)
            cr.move_to(bx + pad_x, by + bh - pad_y - 1.0 * scale)
            cr.show_text(badge_text)

        # Bottom-left Title + Subtitle inside the card
        if abs(offset) < 1.65:
            pad_l = 14.0 * scale
            max_tw = w - pad_l * 2.0
            title = item.get("title", "")
            subtitle = item.get("subtitle", "")

            cr.select_font_face("MesloLGS Nerd Font", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size((14.5 if is_center else 12.5) * scale)
            title_draw = ellipsize_cairo(cr, title, max_tw)

            if subtitle and is_center:
                title_y = y + h - 29.0 * scale
            else:
                title_y = y + h - 14.0 * scale

            # Soft text shadow
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.55 * alpha)
            cr.move_to(x + pad_l, title_y + 1.2)
            cr.show_text(title_draw)

            cr.set_source_rgba(1.0, 1.0, 1.0, (0.98 if is_center else 0.88) * alpha)
            cr.move_to(x + pad_l, title_y)
            cr.show_text(title_draw)

            if subtitle and is_center:
                cr.select_font_face("MesloLGS Nerd Font", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
                cr.set_font_size(11.0 * scale)
                sub_draw = ellipsize_cairo(cr, subtitle, max_tw)
                cr.set_source_rgba(0.86, 0.89, 0.96, 0.85 * alpha)
                cr.move_to(x + pad_l, y + h - 12.0 * scale)
                cr.show_text(sub_draw)

        cr.restore()  # End card clip
        cr.new_path()

        # Outer card border (accent gradient glow on center card, glass rim on side cards)
        rounded_rect_path(cr, x + 0.5, y + 0.5, w - 1.0, h - 1.0, radius)
        if is_center:
            bgrad = cairo.LinearGradient(x, y, x + w, y + h)
            bgrad.add_color_stop_rgba(0.0, acc_r, acc_g, acc_b, 0.95 * alpha)
            bgrad.add_color_stop_rgba(0.5, 1.0, 1.0, 1.0, 0.72 * alpha)
            bgrad.add_color_stop_rgba(1.0, acc2_r, acc2_g, acc2_b, 0.95 * alpha)
            cr.set_source(bgrad)
            cr.set_line_width(2.4)
        else:
            b_alpha = (0.48 if self.hovered_card_idx == idx else 0.24) * alpha
            cr.set_source_rgba(1.0, 1.0, 1.0, b_alpha)
            cr.set_line_width(1.2)
        cr.stroke()

        cr.restore()

    def _draw_nav_arrows(self, cr: cairo.Context, w: float, h: float) -> None:
        cy = h * 0.48
        acc_r, acc_g, acc_b = hex_to_rgb_f(self.palette["accent"])

        for side, enabled, ax, glyph in (
            ("left", self.target_idx > 0, 30.0, "‹"),
            ("right", self.target_idx < len(self.items) - 1, w - 30.0, "›"),
        ):
            if not enabled:
                continue
            hovered = self.hovered_arrow == side
            r = 20.0
            cr.save()
            cr.new_path()
            cr.arc(ax, cy, r, 0, 2 * math.pi)
            if hovered:
                cr.set_source_rgba(acc_r, acc_g, acc_b, 0.42)
            else:
                cr.set_source_rgba(0.08, 0.10, 0.16, 0.58)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.55 if hovered else 0.28)
            cr.set_line_width(1.2)
            cr.stroke()

            cr.select_font_face("MesloLGS Nerd Font", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(24.0)
            ext = cr.text_extents(glyph)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.96 if hovered else 0.84)
            cr.move_to(ax - ext.width / 2.0 - ext.x_bearing, cy - ext.height / 2.0 - ext.y_bearing)
            cr.show_text(glyph)
            cr.new_path()
            cr.restore()

    def _draw_dots(self, cr: cairo.Context, w: float, h: float) -> None:
        n = len(self.items)
        if n <= 1:
            return
        acc_r, acc_g, acc_b = hex_to_rgb_f(self.palette["accent"])
        y = h - 10.0

        # Show up to 15 compact indicator dots (windowed if >15 items)
        max_dots = 15
        if n <= max_dots:
            indices = list(range(n))
        else:
            half = max_dots // 2
            start = max(0, min(n - max_dots, self.target_idx - half))
            indices = list(range(start, start + max_dots))

        gap = 12.0
        total_w = (len(indices) - 1) * gap
        sx = (w - total_w) / 2.0

        for pos, idx in enumerate(indices):
            x = sx + pos * gap
            is_sel = idx == self.target_idx
            if is_sel:
                cr.new_path()
                rounded_rect_path(cr, x - 9.0, y - 3.0, 18.0, 6.0, 3.0)
                cr.set_source_rgba(acc_r, acc_g, acc_b, 0.95)
                cr.fill()
            else:
                cr.new_path()
                cr.arc(x, y, 2.8, 0, 2 * math.pi)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.30)
                cr.fill()

    def _on_draw(self, _widget, cr: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        cx = w / 2.0
        cy = h * 0.47

        self._hit_boxes = []

        if not self.items:
            cr.select_font_face("MesloLGS Nerd Font", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(14.0)
            msg = "No matching items"
            ext = cr.text_extents(msg)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.55)
            cr.move_to(cx - ext.width / 2.0, cy)
            cr.show_text(msg)
            return False

        # Collect visible cards and sort back-to-front by |offset|
        visible: list[tuple[float, int, float]] = []
        for idx in range(len(self.items)):
            offset = idx - self.scroll_pos
            if abs(offset) <= 2.45:
                visible.append((abs(offset), idx, offset))
        visible.sort(key=lambda t: t[0], reverse=True)

        for _dist, idx, offset in visible:
            self._draw_card(cr, self.items[idx], idx, cx, cy, offset)

        self._draw_nav_arrows(cr, w, h)
        self._draw_dots(cr, w, h)
        return False


class ThemeCarouselWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_app_paintable(True)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(self, "theme-switcher")
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)

        self.palette = load_palette()
        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(build_css(self.palette).encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self.mode = "themes"  # "themes" | "wallpapers"
        self.all_themes: list[dict[str, Any]] = []
        self.all_wallpapers: list[dict[str, Any]] = []
        self.active_browse_theme: dict[str, Any] | None = None
        self.last_theme_id: str = ""
        self._suppress_search = False

        # Root Apple Liquid Glass container
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.get_style_context().add_class("glass-shell")
        root.set_size_request(1160, -1)
        self.add(root)

        # Top header bar
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        root.pack_start(header, False, False, 0)

        self.back_btn = Gtk.Button(label="← Themes")
        self.back_btn.get_style_context().add_class("glass-btn")
        self.back_btn.get_style_context().add_class("back-btn")
        self.back_btn.set_can_focus(False)
        self.back_btn.set_no_show_all(True)
        self.back_btn.connect("clicked", lambda *_: self._show_themes(restore_theme_id=self.last_theme_id))
        header.pack_start(self.back_btn, False, False, 0)

        self.title_lbl = Gtk.Label(label="󰏘  Themes")
        self.title_lbl.get_style_context().add_class("header-title")
        self.title_lbl.set_xalign(0.0)
        header.pack_start(self.title_lbl, False, False, 2)

        self.search_entry = Gtk.Entry()
        self.search_entry.get_style_context().add_class("search-entry")
        self.search_entry.set_placeholder_text("Search themes...")
        self.search_entry.connect("changed", self._on_search_changed)
        header.set_center_widget(self.search_entry)

        close_btn = Gtk.Button(label="✕")
        close_btn.get_style_context().add_class("glass-btn")
        close_btn.get_style_context().add_class("close-btn")
        close_btn.set_can_focus(False)
        close_btn.connect("clicked", lambda *_: self.close_app())
        header.pack_end(close_btn, False, False, 0)

        self.counter_lbl = Gtk.Label(label="1 / 1")
        self.counter_lbl.get_style_context().add_class("counter-pill")
        header.pack_end(self.counter_lbl, False, False, 0)

        # Horizontal Carousel Stage
        self.stage = CarouselStage(
            palette=self.palette,
            on_activate=self._on_activate_current,
            on_selection_change=self._on_selection_change,
        )
        root.pack_start(self.stage, True, True, 0)

        # Bottom controls & hints bar
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        root.pack_start(footer, False, False, 0)

        self.hint_lbl = Gtk.Label()
        self.hint_lbl.get_style_context().add_class("hint-label")
        self.hint_lbl.set_xalign(0.0)
        footer.pack_start(self.hint_lbl, True, True, 0)

        for lbl, action in (
            ("󰸉 Cycle", self._action_cycle),
            ("󰌁 Extract", self._action_extract),
            ("󰋩 Waypaper", self._action_waypaper),
        ):
            btn = Gtk.Button(label=lbl)
            btn.get_style_context().add_class("glass-btn")
            btn.set_can_focus(False)
            btn.connect("clicked", action)
            footer.pack_end(btn, False, False, 0)

        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", lambda *_: self.close_app())

        self._load_themes_data()
        self._show_themes()

    def _load_themes_data(self) -> None:
        state = ENGINE.load_state()
        active_id = state.get("active_theme", "")
        themes = ENGINE.discover_themes()

        preview_targets: list[Path] = []
        chosen_by_id: dict[str, Path] = {}
        for t in themes:
            if t["wallpapers"]:
                saved = state.get("theme_wallpapers", {}).get(t["id"], "")
                chosen = Path(saved) if saved and Path(saved) in t["wallpapers"] else t["wallpapers"][0]
                preview_targets.append(chosen)
                chosen_by_id[t["id"]] = chosen

        rect_map = ENGINE.ensure_rect_thumbnails_parallel(preview_targets, width=440, height=248)

        items: list[dict[str, Any]] = []
        for t in themes:
            wp_count = len(t["wallpapers"])
            if t["id"] in chosen_by_id:
                preview_path = rect_map.get(chosen_by_id[t["id"]], "")
            else:
                preview_path = ENGINE.ensure_rect_swatch(t["id"], t.get("palette"), width=440, height=248)

            mode_lbl = "Dynamic" if t["mode"] == "dynamic" else "Curated"
            wp_lbl = f"{wp_count} wallpaper{'s' if wp_count != 1 else ''}" if wp_count > 0 else "Palette only"
            items.append(
                {
                    "id": t["id"],
                    "title": f"{t['icon']}  {t['name']}",
                    "raw_name": t["name"],
                    "icon": t["icon"],
                    "subtitle": f"{mode_lbl} · {wp_lbl}",
                    "mode": t["mode"],
                    "wallpaper_count": wp_count,
                    "active": t["id"] == active_id,
                    "preview_path": preview_path,
                    "search_key": f"{t['id']} {t['name']} {mode_lbl}".lower(),
                }
            )
        self.all_themes = items

    def _show_themes(self, restore_theme_id: str = "") -> None:
        self.mode = "themes"
        self.active_browse_theme = None
        self.back_btn.hide()
        self.title_lbl.set_text("󰏘  Themes")
        self.hint_lbl.set_text(
            "←/→ or Scroll: Slide  ·  Enter/Click: Preview Wallpapers  ·  Shift+Enter: Quick Apply  ·  Esc: Close"
        )
        self._set_search_text("", placeholder="Search themes...")

        sel_idx = 0
        for i, item in enumerate(self.all_themes):
            if restore_theme_id and item["id"] == restore_theme_id:
                sel_idx = i
                break
            if not restore_theme_id and item.get("active"):
                sel_idx = i

        self.stage.set_items(self.all_themes, selected_idx=sel_idx, snap=True)

    def _show_wallpapers(self, theme_item: dict[str, Any]) -> None:
        theme_id = theme_item["id"]
        theme = ENGINE.find_theme(theme_id)
        if theme is None or not theme["wallpapers"]:
            self._apply_and_close(["--theme", theme_id])
            return

        self.mode = "wallpapers"
        self.active_browse_theme = theme_item
        self.last_theme_id = theme_id

        state = ENGINE.load_state()
        active_theme = state.get("active_theme", "")
        active_wp = state.get("active_wallpaper", "")
        saved_wp = state.get("theme_wallpapers", {}).get(theme_id, "")

        wallpapers: list[Path] = theme["wallpapers"]
        rect_map = ENGINE.ensure_rect_thumbnails_parallel(wallpapers, width=440, height=248)

        items: list[dict[str, Any]] = []
        sel_idx = 0
        found_active = False
        for i, wp in enumerate(wallpapers):
            wp_str = str(wp)
            is_active = wp_str == active_wp and theme_id == active_theme
            if is_active:
                sel_idx = i
                found_active = True
            elif not found_active and wp_str == saved_wp:
                sel_idx = i

            items.append(
                {
                    "path": wp_str,
                    "title": ENGINE.pretty_wallpaper_name(wp),
                    "subtitle": wp.name,
                    "active": is_active,
                    "preview_path": rect_map.get(wp, wp_str),
                    "search_key": f"{wp.stem} {wp.name}".lower(),
                }
            )

        self.all_wallpapers = items
        self.back_btn.show()
        self.title_lbl.set_text(f"{theme_item['icon']}  {theme_item['raw_name']}")
        self.hint_lbl.set_text(
            "←/→ or Scroll: Slide  ·  Enter/Click: Apply Wallpaper  ·  Shift+Enter: Palette Only  ·  Esc: Back"
        )
        self._set_search_text("", placeholder=f"Filter {len(items)} wallpapers...")
        self.stage.set_items(self.all_wallpapers, selected_idx=sel_idx, snap=True)

    def _set_search_text(self, text: str, placeholder: str | None = None) -> None:
        self._suppress_search = True
        self.search_entry.set_text(text)
        if placeholder is not None:
            self.search_entry.set_placeholder_text(placeholder)
        self._suppress_search = False

    def _on_search_changed(self, entry: Gtk.Entry) -> None:
        if self._suppress_search:
            return
        query = entry.get_text().strip().lower()
        source = self.all_themes if self.mode == "themes" else self.all_wallpapers
        if not query:
            filtered = source
        else:
            tokens = query.split()
            filtered = [it for it in source if all(tok in it["search_key"] for tok in tokens)]
        self.stage.set_items(filtered, selected_idx=0, snap=True)

    def _on_selection_change(self, idx: int, total: int) -> None:
        if total == 0:
            self.counter_lbl.set_text("0 / 0")
        else:
            self.counter_lbl.set_text(f"{idx + 1} / {total}")

    def _on_activate_current(self, quick: bool = False) -> None:
        item = self.stage.current_item()
        if item is None:
            return

        if self.mode == "themes":
            self.last_theme_id = item["id"]
            if quick or item.get("wallpaper_count", 0) == 0:
                self._apply_and_close(["--theme", item["id"]])
            else:
                self._show_wallpapers(item)
        else:
            assert self.active_browse_theme is not None
            tid = self.active_browse_theme["id"]
            if quick:
                self._apply_and_close(["--theme", tid, "--no-wallpaper"])
            else:
                self._apply_and_close(["--theme", tid, "--wallpaper", item["path"]])

    def _apply_and_close(self, args: list[str]) -> None:
        self.hide()
        subprocess.Popen(
            ["python3", str(APPLY_SCRIPT), *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.close_app()

    def _action_cycle(self, *_args) -> None:
        self._apply_and_close(["--cycle-wallpaper"])

    def _action_extract(self, *_args) -> None:
        self._apply_and_close(["--extract-current"])

    def _action_waypaper(self, *_args) -> None:
        self.hide()
        subprocess.Popen(["waypaper"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close_app()

    def _on_key_press(self, _widget, event) -> bool:
        key = event.keyval
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)

        if key == Gdk.KEY_Escape:
            if self.search_entry.get_text():
                self.search_entry.set_text("")
                return True
            if self.mode == "wallpapers":
                self._show_themes(restore_theme_id=self.last_theme_id)
                return True
            self.close_app()
            return True

        if key in (Gdk.KEY_Left, Gdk.KEY_Up, Gdk.KEY_ISO_Left_Tab):
            self.stage.slide_by(-1)
            return True
        if key in (Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_Tab):
            self.stage.slide_by(1)
            return True
        if key == Gdk.KEY_Page_Up:
            self.stage.slide_by(-4)
            return True
        if key == Gdk.KEY_Page_Down:
            self.stage.slide_by(4)
            return True
        if key == Gdk.KEY_Home and not self.search_entry.has_focus():
            self.stage.slide_to(0)
            return True
        if key == Gdk.KEY_End and not self.search_entry.has_focus():
            self.stage.slide_to(max(0, len(self.stage.items) - 1))
            return True
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._on_activate_current(quick=shift)
            return True

        # Vim h/l when search box is empty & unfocused
        if not self.search_entry.has_focus() and not self.search_entry.get_text():
            if key == Gdk.KEY_h:
                self.stage.slide_by(-1)
                return True
            if key == Gdk.KEY_l:
                self.stage.slide_by(1)
                return True

        # Typing printable characters automatically routes into search bar without swallowing first key
        uni = Gdk.keyval_to_unicode(key)
        if uni and chr(uni).isprintable() and not (event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK)):
            if not self.search_entry.has_focus():
                cur = self.search_entry.get_text()
                self.search_entry.set_text(cur + chr(uni))
                self.search_entry.grab_focus()
                self.search_entry.set_position(-1)
                return True

        return False

    def close_app(self) -> None:
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        Gtk.main_quit()


def toggle_existing_instance() -> bool:
    """If carousel is already open, close it cleanly and return True."""
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        if pid != os.getpid():
            os.kill(pid, signal.SIGTERM)
            PID_FILE.unlink(missing_ok=True)
            return True
    except ProcessLookupError:
        PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    return False


def main() -> int:
    if "--check" in sys.argv:
        print("theme-carousel.py check: OK")
        return 0

    if toggle_existing_instance():
        return 0

    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")

    win = ThemeCarouselWindow()
    signal.signal(signal.SIGTERM, lambda *_: GLib.idle_add(win.close_app))
    signal.signal(signal.SIGINT, lambda *_: GLib.idle_add(win.close_app))

    win.show_all()
    if win.mode == "themes":
        win.back_btn.hide()
    # Don't highlight search entry initially so h/l & arrows feel clean; typing focuses automatically
    win.set_focus(None)

    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
