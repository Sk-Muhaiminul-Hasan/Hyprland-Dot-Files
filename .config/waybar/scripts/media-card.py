#!/usr/bin/env python3
"""
Apple Liquid Glass Hover Media Card for Waybar + Hyprland.

Runs quietly in the background and smoothly pops up a dedicated, standalone
frosted-glass Now Playing card (album art / video thumbnail, track info,
live seekable progress bar, and playback controls) whenever the pointer
hovers over Waybar's center time pill — or when toggled via SIGUSR1.
Reloads its theme colors live on SIGUSR2.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

# gtk-layer-shell MUST be preloaded before libwayland-client (loaded by GTK3).
# Auto re-exec with LD_PRELOAD if launched directly without it.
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

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None
    ImageDraw = None

STATE_FILE = Path.home() / ".config" / "themes" / "state.json"
PID_FILE = Path("/tmp/waybar_media_card.pid")
ART_CACHE = Path("/tmp/waybar_media_card_art.png")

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

PLAYER_META = {
    "spotify": ("󰓇", "Spotify"),
    "ytm": ("󰗃", "YouTube Music"),
    "youtube": ("󰗃", "YouTube"),
    "brave": ("󰖟", "Brave"),
    "chromium": ("󰊯", "Chrome"),
    "chrome": ("󰊯", "Chrome"),
    "firefox": ("󰈹", "Firefox"),
    "vlc": ("󰕼", "VLC"),
    "mpv": ("󰕧", "MPV"),
}


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.strip().lstrip("#")[:6]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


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


def build_css(palette: dict[str, str]) -> str:
    r1, g1, b1 = hex_to_rgb(palette["bg1"])
    r2, g2, b2 = hex_to_rgb(palette["bg2"])
    ra, ga, ba = hex_to_rgb(palette["accent"])
    tint = (
        int(r2 * 0.68 + ra * 0.18 + 255 * 0.14),
        int(g2 * 0.68 + ga * 0.18 + 255 * 0.14),
        int(b2 * 0.68 + ba * 0.18 + 255 * 0.14),
    )

    return f"""
window,
window.background {{
    background-color: transparent;
    background-image: none;
}}

.media-card {{
    background-color: transparent;
    background-image: linear-gradient(
        160deg,
        rgba(255, 255, 255, 0.26) 0%,
        {rgba_str(tint, 0.36)} 44%,
        {rgba_str((r1, g1, b1), 0.46)} 100%
    );
    border: 1px solid rgba(255, 255, 255, 0.26);
    border-top-color: rgba(255, 255, 255, 0.48);
    border-radius: 22px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.38);
    padding: 14px 16px;
    margin: 0px;
    font-family: "MesloLGS Nerd Font", "Adwaita Sans", "Noto Sans", sans-serif;
}}

.art-frame {{
    background-image: linear-gradient(
        145deg,
        rgba(255, 255, 255, 0.20) 0%,
        {rgba_str((ra, ga, ba), 0.26)} 100%
    );
    border: 1px solid rgba(255, 255, 255, 0.28);
    border-radius: 14px;
    min-width: 72px;
    min-height: 72px;
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.28);
}}

.art-fallback-icon {{
    font-size: 28px;
    color: {palette['accent']};
    text-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
}}

.player-badge {{
    background-color: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.20);
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
    color: {palette['fg0']};
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}

.status-playing {{
    font-size: 11px;
    font-weight: 700;
    color: {palette['accent']};
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.50);
}}

.status-paused {{
    font-size: 11px;
    font-weight: 600;
    color: {palette['fg1']};
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}

.media-title {{
    font-size: 14px;
    font-weight: 700;
    color: #ffffff;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.50);
}}

.media-subtitle {{
    font-size: 12px;
    font-weight: 500;
    color: {palette['fg1']};
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}

.time-label {{
    font-size: 10.5px;
    font-weight: 600;
    color: rgba(255, 255, 255, 0.78);
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}

scale.media-progress trough {{
    background-color: rgba(255, 255, 255, 0.20);
    border-radius: 999px;
    min-height: 5px;
    border: none;
}}

scale.media-progress highlight {{
    background-color: {palette['accent']};
    border-radius: 999px;
    min-height: 5px;
}}

scale.media-progress slider {{
    background-color: #ffffff;
    border: 2px solid {palette['accent']};
    border-radius: 999px;
    min-width: 12px;
    min-height: 12px;
    margin: -4px 0;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
}}

button.ctrl-btn {{
    background-color: rgba(255, 255, 255, 0.12);
    background-image: none;
    border: 1px solid rgba(255, 255, 255, 0.20);
    border-radius: 999px;
    color: #ffffff;
    font-size: 15px;
    min-width: 34px;
    min-height: 34px;
    padding: 0;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.25);
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
    transition: all 0.18s ease;
}}

button.ctrl-btn:hover {{
    background-color: rgba(255, 255, 255, 0.24);
    border-color: rgba(255, 255, 255, 0.42);
}}

button.ctrl-play {{
    background-color: {palette['accent']};
    background-image: linear-gradient(
        180deg,
        rgba(255, 255, 255, 0.24) 0%,
        rgba(255, 255, 255, 0.0) 100%
    );
    border: 1px solid rgba(255, 255, 255, 0.38);
    border-radius: 999px;
    color: {palette['bg0']};
    font-size: 17px;
    font-weight: 700;
    min-width: 40px;
    min-height: 40px;
    padding: 0;
    box-shadow: 0 4px 12px {rgba_str((ra, ga, ba), 0.45)};
    text-shadow: none;
    transition: all 0.18s ease;
}}

button.ctrl-play:hover {{
    opacity: 0.92;
}}

.idle-icon {{
    font-size: 20px;
    color: {palette['accent']};
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
}}

.idle-title {{
    font-size: 13px;
    font-weight: 700;
    color: #ffffff;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
}}

.idle-date {{
    font-size: 11.5px;
    color: {palette['fg1']};
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
}}
"""


def find_hypr_socket() -> str | None:
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig:
        candidate = os.path.join(runtime, "hypr", sig, ".socket.sock")
        if os.path.exists(candidate):
            return candidate
    hypr_dir = Path(runtime) / "hypr"
    if hypr_dir.is_dir():
        socks = sorted(
            hypr_dir.glob("*/.socket.sock"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if socks:
            return str(socks[0])
    return None


def hypr_ipc(cmd: str) -> str:
    """Fast direct Hyprland UNIX socket query (~0.1ms) with hyprctl fallback."""
    sock_path = find_hypr_socket()
    if sock_path:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.2)
                s.connect(sock_path)
                s.sendall(cmd.encode("utf-8"))
                chunks = []
                while True:
                    data = s.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
                out = b"".join(chunks).decode("utf-8", errors="ignore")
                if out:
                    return out
        except Exception:
            pass
    try:
        args = ["hyprctl"]
        if cmd.startswith("j/"):
            args.extend(["-j", cmd[2:]])
        else:
            args.append(cmd)
        res = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=0.5)
        if res.returncode == 0:
            return res.stdout
    except Exception:
        pass
    return ""


def get_cursor_pos() -> tuple[int, int] | None:
    raw = hypr_ipc("cursorpos")
    if not raw or "," not in raw:
        return None
    try:
        x_s, y_s = raw.strip().split(",", 1)
        return int(float(x_s.strip())), int(float(y_s.strip()))
    except Exception:
        return None


def get_focused_monitor() -> dict[str, float] | None:
    raw = hypr_ipc("j/monitors")
    if not raw:
        return None
    try:
        monitors = json.loads(raw)
        if not monitors:
            return None
        chosen = next((m for m in monitors if m.get("focused")), monitors[0])
        scale = float(chosen.get("scale", 1.0)) or 1.0
        transform = int(chosen.get("transform", 0))
        w_px = float(chosen.get("height" if transform in (1, 3, 5, 7) else "width", 1920))
        logical_w = w_px / scale
        return {
            "x": float(chosen.get("x", 0)),
            "y": float(chosen.get("y", 0)),
            "w": logical_w,
            "center_x": float(chosen.get("x", 0)) + logical_w / 2.0,
        }
    except Exception:
        return None


def fmt_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def resolve_player_badge(player_name: str) -> tuple[str, str]:
    low = player_name.lower()
    for key, (icon, label) in PLAYER_META.items():
        if key in low:
            return icon, label
    return "󰎈", (player_name.replace("_", " ").title() if player_name else "Media")


def query_media() -> dict[str, Any] | None:
    try:
        res = subprocess.run(
            [
                "playerctl",
                "metadata",
                "--format",
                "{{status}}||{{playerName}}||{{title}}||{{artist}}||{{album}}||{{mpris:artUrl}}||{{mpris:length}}||{{position}}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=0.7,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        parts = res.stdout.strip().split("||")
        while len(parts) < 8:
            parts.append("")
        status, player, title, artist, album, art_url, length_us, pos_us = parts[:8]
        if status not in {"Playing", "Paused"} or not title.strip():
            return None

        length_s = int(length_us) / 1_000_000.0 if length_us.isdigit() else 0.0
        pos_s = int(pos_us) / 1_000_000.0 if pos_us.isdigit() else 0.0
        return {
            "status": status,
            "player": player.strip(),
            "title": title.strip(),
            "artist": artist.strip(),
            "album": album.strip(),
            "art_url": art_url.strip(),
            "length": length_s,
            "position": pos_s,
        }
    except Exception:
        return None


def render_rounded_art(art_url: str, size: int = 72, radius: int = 14) -> Path | None:
    if not art_url or Image is None or ImageDraw is None:
        return None
    try:
        img = None
        if art_url.startswith("file://"):
            local_path = Path(urllib.request.url2pathname(art_url[7:]))
            if local_path.exists():
                img = Image.open(local_path).convert("RGBA")
        elif art_url.startswith(("http://", "https://")):
            req = urllib.request.Request(art_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                img = Image.open(io.BytesIO(resp.read())).convert("RGBA")

        if img is None:
            return None

        # Center-crop square then resize cleanly
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        img = img.crop((left, top, left + side, top + side)).resize(
            (size, size), Image.Resampling.LANCZOS
        )

        # Anti-aliased rounded mask (4x supersampled)
        mask = Image.new("L", (size * 4, size * 4), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=radius * 4, fill=255)
        mask = mask.resize((size, size), Image.Resampling.LANCZOS)
        img.putalpha(mask)
        img.save(ART_CACHE, "PNG")
        return ART_CACHE
    except Exception:
        return None


class MediaCardWindow(Gtk.Window):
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
        GtkLayerShell.set_namespace(self, "waybar-media-card")
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 48)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)

        self.css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self.reload_css()

        self.is_shown = False
        self.pinned = False
        self.pointer_in_card = False
        self.last_hover_ts = 0.0
        self.monitor_info: dict[str, float] | None = None
        self.last_mon_refresh = 0.0
        self.last_art_url = ""
        self.seeking_internally = False
        self.current_length = 0.0

        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", self._on_enter)
        self.connect("leave-notify-event", self._on_leave)

        # Root glass card container
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.card.get_style_context().add_class("media-card")
        self.card.set_size_request(344, -1)
        self.add(self.card)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.card.pack_start(self.stack, True, True, 0)

        self._build_media_view()
        self._build_idle_view()

        # Keep hidden initially until hovered (avoid premature map/unmap before Gtk.main)
        self.card.show_all()

        # Timers
        GLib.timeout_add(70, self._poll_hover)
        GLib.timeout_add(900, self._refresh_media)

    def _build_media_view(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # Top info row: art + metadata
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=13)
        box.pack_start(top, False, False, 0)

        self.art_frame = Gtk.Box()
        self.art_frame.get_style_context().add_class("art-frame")
        self.art_frame.set_halign(Gtk.Align.CENTER)
        self.art_frame.set_valign(Gtk.Align.CENTER)
        self.art_image = Gtk.Image()
        self.art_fallback = Gtk.Label(label="󰎈")
        self.art_fallback.get_style_context().add_class("art-fallback-icon")
        self.art_stack = Gtk.Stack()
        self.art_stack.add_named(self.art_fallback, "icon")
        self.art_stack.add_named(self.art_image, "img")
        self.art_frame.pack_start(self.art_stack, True, True, 0)
        top.pack_start(self.art_frame, False, False, 0)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        meta.set_valign(Gtk.Align.CENTER)
        top.pack_start(meta, True, True, 0)

        badge_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        meta.pack_start(badge_row, False, False, 0)

        self.player_badge = Gtk.Label(label="󰎈 Media")
        self.player_badge.get_style_context().add_class("player-badge")
        badge_row.pack_start(self.player_badge, False, False, 0)

        self.status_label = Gtk.Label(label="● Playing")
        self.status_label.get_style_context().add_class("status-playing")
        badge_row.pack_end(self.status_label, False, False, 0)

        self.title_label = Gtk.Label(label="Track Title")
        self.title_label.get_style_context().add_class("media-title")
        self.title_label.set_xalign(0.0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.set_max_width_chars(24)
        meta.pack_start(self.title_label, False, False, 0)

        self.subtitle_label = Gtk.Label(label="Artist")
        self.subtitle_label.get_style_context().add_class("media-subtitle")
        self.subtitle_label.set_xalign(0.0)
        self.subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.subtitle_label.set_max_width_chars(26)
        meta.pack_start(self.subtitle_label, False, False, 0)

        # Progress bar row
        self.progress_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.pack_start(self.progress_row, False, False, 0)

        self.pos_label = Gtk.Label(label="0:00")
        self.pos_label.get_style_context().add_class("time-label")
        self.progress_row.pack_start(self.pos_label, False, False, 0)

        self.progress_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 100.0, 1.0)
        self.progress_scale.set_draw_value(False)
        self.progress_scale.get_style_context().add_class("media-progress")
        self.progress_scale.connect("change-value", self._on_seek)
        self.progress_row.pack_start(self.progress_scale, True, True, 0)

        self.dur_label = Gtk.Label(label="0:00")
        self.dur_label.get_style_context().add_class("time-label")
        self.progress_row.pack_end(self.dur_label, False, False, 0)

        # Controls row
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        controls.set_halign(Gtk.Align.CENTER)
        box.pack_start(controls, False, False, 0)

        prev_btn = Gtk.Button(label="󰒮")
        prev_btn.get_style_context().add_class("ctrl-btn")
        prev_btn.connect("clicked", lambda *_: self._player_cmd("previous"))
        controls.pack_start(prev_btn, False, False, 0)

        self.play_btn = Gtk.Button(label="󰏤")
        self.play_btn.get_style_context().add_class("ctrl-play")
        self.play_btn.connect("clicked", lambda *_: self._player_cmd("play-pause"))
        controls.pack_start(self.play_btn, False, False, 0)

        next_btn = Gtk.Button(label="󰒭")
        next_btn.get_style_context().add_class("ctrl-btn")
        next_btn.connect("clicked", lambda *_: self._player_cmd("next"))
        controls.pack_start(next_btn, False, False, 0)

        self.stack.add_named(box, "media")

    def _build_idle_view(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_valign(Gtk.Align.CENTER)

        icon = Gtk.Label(label="󰝛")
        icon.get_style_context().add_class("idle-icon")
        box.pack_start(icon, False, False, 0)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.pack_start(text_box, True, True, 0)

        title = Gtk.Label(label="Nothing Playing")
        title.get_style_context().add_class("idle-title")
        title.set_xalign(0.0)
        text_box.pack_start(title, False, False, 0)

        self.idle_date = Gtk.Label(label="")
        self.idle_date.get_style_context().add_class("idle-date")
        self.idle_date.set_xalign(0.0)
        text_box.pack_start(self.idle_date, False, False, 0)

        self.stack.add_named(box, "idle")

    def reload_css(self) -> None:
        css = build_css(load_palette())
        try:
            self.css_provider.load_from_data(css.encode("utf-8"))
        except Exception:
            pass

    def toggle_pin(self) -> None:
        self.pinned = not self.pinned
        if self.pinned:
            self._show_card()
        else:
            self._hide_card()

    def _on_enter(self, *_args: Any) -> bool:
        self.pointer_in_card = True
        self.last_hover_ts = time.monotonic()
        return False

    def _on_leave(self, *_args: Any) -> bool:
        self.pointer_in_card = False
        return False

    def _player_cmd(self, action: str) -> None:
        subprocess.Popen(["playerctl", action], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        GLib.timeout_add(160, self._refresh_media_once)

    def _on_seek(self, _scale: Gtk.Scale, _scroll: Any, value: float) -> bool:
        if self.seeking_internally or self.current_length <= 0:
            return False
        target = max(0.0, min(self.current_length, value))
        subprocess.Popen(
            ["playerctl", "position", f"{target:.1f}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return False

    def _show_card(self) -> None:
        if not self.is_shown:
            self.is_shown = True
            self._refresh_media_once()
            self.show_all()
            self._sync_progress_visibility()

    def _hide_card(self) -> None:
        if self.is_shown:
            self.hide()
            self.is_shown = False

    def _sync_progress_visibility(self) -> None:
        if self.current_length > 1.0:
            self.progress_row.show()
        else:
            self.progress_row.hide()

    def _poll_hover(self) -> bool:
        now = time.monotonic()
        if self.monitor_info is None or (now - self.last_mon_refresh) > 2.5:
            self.monitor_info = get_focused_monitor()
            self.last_mon_refresh = now

        if self.monitor_info is None:
            return True

        pos = get_cursor_pos()
        if pos is None:
            return True

        cx, cy = pos
        center_x = self.monitor_info["center_x"]
        top_y = self.monitor_info["y"]

        in_clock_pill = abs(cx - center_x) <= 95 and (top_y - 2) <= cy <= (top_y + 48)
        in_card_zone = abs(cx - center_x) <= 195 and (top_y - 2) <= cy <= (top_y + 245)

        if in_clock_pill:
            self.last_hover_ts = now
            self._show_card()
        elif self.is_shown:
            if self.pinned or self.pointer_in_card or in_card_zone:
                self.last_hover_ts = now
            elif (now - self.last_hover_ts) > 0.28:
                self._hide_card()

        return True

    def _load_art_async(self, art_url: str) -> None:
        def worker() -> None:
            path = render_rounded_art(art_url)
            GLib.idle_add(self._apply_art_result, art_url, path)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_art_result(self, art_url: str, path: Path | None) -> bool:
        if art_url != self.last_art_url:
            return False
        if path and path.exists():
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
                self.art_image.set_from_pixbuf(pixbuf)
                self.art_stack.set_visible_child_name("img")
                return False
            except Exception:
                pass
        self.art_stack.set_visible_child_name("icon")
        return False

    def _refresh_media_once(self) -> bool:
        self._refresh_media()
        return False

    def _refresh_media(self) -> bool:
        if not self.is_shown:
            return True

        media = query_media()
        if not media:
            self.idle_date.set_text(datetime.datetime.now().strftime("%A, %d %B %Y"))
            self.stack.set_visible_child_name("idle")
            self.current_length = 0.0
            return True

        icon, label = resolve_player_badge(media["player"])
        self.player_badge.set_text(f"{icon}  {label}")
        self.art_fallback.set_text(icon)
        self.title_label.set_text(media["title"])
        subtitle = media["artist"] or media["album"] or label
        self.subtitle_label.set_text(subtitle)

        sc = self.status_label.get_style_context()
        if media["status"] == "Playing":
            self.status_label.set_text("● Playing")
            sc.remove_class("status-paused")
            sc.add_class("status-playing")
            self.play_btn.set_label("󰏤")
        else:
            self.status_label.set_text("󰏤 Paused")
            sc.remove_class("status-playing")
            sc.add_class("status-paused")
            self.play_btn.set_label("󰐊")

        self.current_length = media["length"]
        if media["length"] > 1.0:
            self.seeking_internally = True
            self.progress_scale.set_range(0.0, media["length"])
            self.progress_scale.set_value(min(media["position"], media["length"]))
            self.seeking_internally = False
            self.pos_label.set_text(fmt_time(media["position"]))
            self.dur_label.set_text(fmt_time(media["length"]))
        self._sync_progress_visibility()

        if media["art_url"] != self.last_art_url:
            self.last_art_url = media["art_url"]
            if media["art_url"]:
                self._load_art_async(media["art_url"])
            else:
                self.art_stack.set_visible_child_name("icon")

        self.stack.set_visible_child_name("media")
        return True


def ensure_single_instance() -> None:
    if PID_FILE.exists():
        try:
            old_pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if old_pid != os.getpid():
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(0.1)
        except Exception:
            pass
    try:
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    if "--check" in sys.argv:
        css = build_css(load_palette())
        media = query_media()
        print(json.dumps({"css_bytes": len(css), "media_detected": bool(media), "media": media}, indent=2))
        return 0

    ensure_single_instance()
    win = MediaCardWindow()
    if "--test-show" in sys.argv:
        GLib.timeout_add(150, lambda: (win._show_card(), False)[1])
        GLib.timeout_add(4500, lambda: (Gtk.main_quit(), False)[1])

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (win.toggle_pin(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (win.reload_css(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (Gtk.main_quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (Gtk.main_quit(), False)[1])

    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
