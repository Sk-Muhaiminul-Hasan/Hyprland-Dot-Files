#!/usr/bin/env python3
"""
cava-player.py
All-In-One Terminal Music Dashboard, Audio Visualizer & Synchronized Subtitles
Features:
- Live Now Playing song info (Spotify, YouTube in browser, or any MPRIS player)
- Synchronized subtitles / karaoke lyrics (Offline .lrc files + auto-cache)
- High-res album art in Kitty terminal (with Unicode vinyl fallback)
- Real-time animated progress bar and playback controls
- Live embedded CAVA audio visualizer with sub-character smooth block bars
- Dynamic album-art color palette matching + curated neon themes + rainbow mode
- Interactive hotkeys:
    Space : Play / Pause
    s     : Launch Spotify
    y     : Launch YouTube Music in browser
    n / p : Next / Previous track
    l     : Toggle Subtitles (On / Off)
    t     : Cycle Color Theme
    + / - : Sensitivity Up / Down
    q     : Quit
"""

import sys
import os
import re
import time
import signal
import termios
import tty
import select
import shutil
import subprocess
import threading
import urllib.request
import urllib.parse
import json
import io
import colorsys
from pathlib import Path
from PIL import Image
import ctypes
import unicodedata

# Unicode & Terminal column width calculation
try:
    _libc = ctypes.CDLL(None)
    _wcwidth_func = _libc.wcwidth
    def char_width(c):
        w = _wcwidth_func(ord(c))
        return w if w >= 0 else 0
except Exception:
    def char_width(c):
        if unicodedata.combining(c):
            return 0
        code = ord(c)
        if code < 32 or (0x7F <= code < 0xA0) or code == 0x200B:
            return 0
        eaw = unicodedata.east_asian_width(c)
        return 2 if eaw in ("W", "F") else 1

ANSI_RE = re.compile(r"\033\[[0-9;]*[a-zA-Z]")

def str_vis_width(text):
    """Calculates true terminal display column width, ignoring ANSI sequences."""
    clean = ANSI_RE.sub("", text)
    return sum(char_width(c) for c in clean)

def truncate_str_vis(text, max_w, suffix="…"):
    """Truncates string to max visual width without breaking wide characters."""
    if str_vis_width(text) <= max_w:
        return text
    s_w = str_vis_width(suffix)
    cur_w = 0
    res = []
    for c in text:
        w = char_width(c)
        if cur_w + w + s_w > max_w:
            return "".join(res) + suffix
        res.append(c)
        cur_w += w
    return "".join(res)

def make_card_row(left_margin, card_w, inner_content, border_c):
    """Constructs a card row whose left and right borders are 100% aligned."""
    target_inner_w = card_w - 2
    vis_w = str_vis_width(inner_content)
    pad = max(0, target_inner_w - vis_w)
    c_border = f"\033[38;2;{border_c[0]};{border_c[1]};{border_c[2]}m"
    return f"{' ' * left_margin}{c_border}│\033[0m{inner_content}{' ' * pad}{c_border}│\033[0m\033[K\n"

# Block characters for sub-character vertical bar resolution (0-8 micro-steps)
BLOCK_CHARS = (" ", " ", "▂", "▃", "▄", "▅", "▆", "▇", "█")

THEMES = {
    "Cyberpunk": [
        (0, 240, 255), (0, 191, 255), (77, 98, 255), (112, 0, 255),
        (160, 0, 255), (208, 0, 176), (255, 0, 127), (255, 0, 85)
    ],
    "Tokyo Night": [
        (61, 89, 161), (122, 162, 247), (42, 195, 222), (125, 207, 255),
        (180, 249, 248), (187, 154, 247), (255, 158, 100), (247, 118, 142)
    ],
    "Synthwave": [
        (43, 16, 85), (89, 26, 117), (155, 27, 127), (217, 37, 122),
        (255, 63, 108), (255, 110, 64), (255, 159, 28), (255, 224, 102)
    ],
    "Aurora Borealis": [
        (11, 60, 93), (29, 106, 150), (0, 168, 150), (2, 195, 154),
        (82, 183, 136), (116, 198, 157), (149, 213, 178), (183, 228, 199)
    ],
    "Blood Moon": [
        (74, 14, 23), (120, 21, 37), (184, 29, 36), (230, 57, 70),
        (255, 77, 109), (255, 117, 143), (255, 143, 163), (255, 204, 213)
    ],
    "Catppuccin": [
        (137, 180, 250), (116, 199, 236), (137, 220, 235), (148, 226, 213),
        (166, 227, 161), (249, 226, 175), (250, 179, 135), (243, 139, 168)
    ]
}

THEME_NAMES = ["Dynamic Album", "Cyberpunk", "Tokyo Night", "Synthwave", "Aurora Borealis", "Blood Moon", "Catppuccin", "Rainbow Flow"]

COVER_CACHE_PATH = Path("/tmp/cava_dashboard_cover.jpg")
LYRICS_DIR = Path.home() / ".lyrics"
LYRICS_CACHE = Path.home() / ".cache" / "cava_lyrics"
LYRICS_DIR.mkdir(parents=True, exist_ok=True)
LYRICS_CACHE.mkdir(parents=True, exist_ok=True)

class LyricsManager:
    """Manages offline & cached synchronized LRC subtitles for Spotify & YouTube"""
    def __init__(self):
        self.lock = threading.Lock()
        self.current_key = ("", "")
        self.parsed_lyrics = []  # list of (time_sec, text)
        self.status_msg = ""

    def clean_title(self, raw_title, raw_artist=""):
        # Remove common YouTube tags, bracketed junk
        cleaned = re.sub(
            r'[\(\[\{].*?(official|video|audio|lyrics|mv|hd|4k|remastered|visualizer|feat|ft).*?[\)\]\}]',
            '', raw_title, flags=re.I
        )
        cleaned = re.sub(r'[\(\[\{]\s*[\)\]\}]', '', cleaned).strip()

        # If title contains 'Artist - Title'
        for sep in [' - ', ' – ', ' — ', ' : ']:
            if sep in cleaned:
                parts = cleaned.split(sep, 1)
                return parts[0].strip(), parts[1].strip()

        return raw_artist.strip(), cleaned.strip()

    def update_track(self, title, artist):
        artist_clean, title_clean = self.clean_title(title, artist)
        key = (artist_clean.lower(), title_clean.lower())
        with self.lock:
            if key == self.current_key:
                return
            self.current_key = key
            self.parsed_lyrics = []
            self.status_msg = "Fetching subtitles..."

        # 1. Check local offline files first
        if self._load_local(artist_clean, title_clean) or self._load_local(artist, title):
            return

        # 2. Fetch in background and cache offline
        threading.Thread(target=self._fetch_remote, args=(artist_clean, title_clean, key), daemon=True).start()

    def _load_local(self, artist, title):
        if not title:
            return False
        candidates = [
            f"{artist} - {title}.lrc",
            f"{title}.lrc",
            f"{artist}_{title}.lrc",
            f"{title} - {artist}.lrc"
        ]
        for c in candidates:
            for d in [LYRICS_DIR, LYRICS_CACHE]:
                path = d / c
                if path.exists():
                    try:
                        text = path.read_text(encoding="utf-8", errors="ignore")
                        lines = self._parse_lrc(text)
                        if lines:
                            with self.lock:
                                self.parsed_lyrics = lines
                                self.status_msg = ""
                            return True
                    except Exception:
                        pass
        return False

    def _parse_lrc(self, text):
        lines = []
        pattern = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\](.*)')
        for l in text.splitlines():
            m = pattern.match(l.strip())
            if m:
                mins = int(m.group(1))
                secs = float(m.group(2))
                t = mins * 60 + secs
                content = m.group(3).strip()
                lines.append((t, content))
        lines.sort(key=lambda x: x[0])
        return lines

    def _fetch_remote(self, artist, title, key):
        if not title:
            with self.lock:
                self.status_msg = ""
            return

        # Attempt LRCLIB (free open-source lyrics database, no API key required)
        # 1. Exact track/artist query
        try:
            params = urllib.parse.urlencode({'track_name': title, 'artist_name': artist})
            url = f"https://lrclib.net/api/get?{params}"
            req = urllib.request.Request(url, headers={'User-Agent': 'CAVA-Lyrics/1.0'})
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read().decode())
            synced = data.get('syncedLyrics')
            if synced:
                self._save_and_set(artist, title, synced, key)
                return
        except Exception:
            pass

        # 2. Search fallback (great for YouTube titles)
        try:
            query = f"{artist} {title}".strip()
            params = urllib.parse.urlencode({'q': query})
            url = f"https://lrclib.net/api/search?{params}"
            req = urllib.request.Request(url, headers={'User-Agent': 'CAVA-Lyrics/1.0'})
            with urllib.request.urlopen(req, timeout=3) as resp:
                results = json.loads(resp.read().decode())
            for item in results:
                synced = item.get('syncedLyrics')
                if synced:
                    self._save_and_set(artist, title, synced, key)
                    return
        except Exception:
            pass

        with self.lock:
            if self.current_key == key:
                self.status_msg = "No subtitles found"

    def _save_and_set(self, artist, title, synced_lrc, key):
        lines = self._parse_lrc(synced_lrc)
        with self.lock:
            if self.current_key == key:
                self.parsed_lyrics = lines
                self.status_msg = ""

        # Cache locally so future playback is 100% offline
        safe_name = f"{artist} - {title}".replace("/", "_").replace("\\", "_") + ".lrc"
        try:
            (LYRICS_CACHE / safe_name).write_text(synced_lrc, encoding="utf-8")
        except Exception:
            pass

    def get_subtitle(self, current_time):
        with self.lock:
            if not self.parsed_lyrics:
                return self.status_msg, ""

            curr = ""
            nxt = ""
            for i, (t, txt) in enumerate(self.parsed_lyrics):
                if t <= current_time:
                    curr = txt
                    nxt = self.parsed_lyrics[i + 1][1] if i + 1 < len(self.parsed_lyrics) else ""
                else:
                    break

            if not curr:
                # Still in intro or instrumental break
                curr = "♪ ♫ ♪"

            return curr, nxt

class MusicDashboard:
    def __init__(self):
        self.running = True
        self.term_w, self.term_h = shutil.get_terminal_size((80, 24))
        self.theme_index = 0  # Default: Dynamic Album
        self.album_palette = list(THEMES["Cyberpunk"])
        self.rainbow_step = 0
        self.sensitivity = 100
        self.show_lyrics = True
        self.status_banner = ""
        self.status_banner_time = 0.0

        # Lyrics Manager
        self.lyrics_mgr = LyricsManager()

        # Player metadata state
        self.meta_lock = threading.Lock()
        self.player_meta = {
            "status": "Stopped",
            "title": "No music playing",
            "artist": "Waiting for player (Spotify / YouTube / MPRIS)...",
            "album": "",
            "art_url": "",
            "position": 0,
            "length": 0,
            "last_updated": time.time(),
        }
        self.last_art_url = ""
        self.cover_ready = False
        self.is_kitty = "kitty" in os.environ.get("TERM", "").lower() or bool(os.environ.get("KITTY_PID")) or bool(os.environ.get("KITTY_WINDOW_ID"))

        # CAVA process & stream
        self.cava_proc = None
        self.cava_bars = []
        self.num_bars = 40
        self.bars_lock = threading.Lock()
        self.cava_thread = None

        # Thread for polling playerctl
        self.poll_thread = threading.Thread(target=self._player_poll_worker, daemon=True)
        self.poll_thread.start()

    def notify(self, message, duration=3.0):
        self.status_banner = message
        self.status_banner_time = time.time() + duration

    def launch_player(self, player_type):
        if player_type == "spotify":
            self.notify("Launching Spotify in background...")
            smart_spotify = os.path.expanduser("~/.local/bin/spotify")
            if os.path.exists(smart_spotify) and os.access(smart_spotify, os.X_OK):
                subprocess.Popen(
                    [smart_spotify, "--background"],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            elif shutil.which("spotify"):
                subprocess.Popen(
                    ["spotify"],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            elif shutil.which("spotify-launcher"):
                subprocess.Popen(
                    ["spotify-launcher"],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            elif shutil.which("flatpak") and subprocess.run(["flatpak", "info", "com.spotify.Client"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                subprocess.Popen(
                    ["flatpak", "run", "com.spotify.Client"],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            else:
                self.notify("Spotify command not found!")
        elif player_type == "youtube":
            self.notify("Opening YouTube Music...")
            try:
                subprocess.Popen(
                    ["xdg-open", "https://music.youtube.com"],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception:
                self.notify("Failed to open browser!")

    def _player_poll_worker(self):
        while self.running:
            try:
                cmd = [
                    "playerctl", "metadata",
                    "--format",
                    "{{status}}||{{title}}||{{artist}}||{{album}}||{{mpris:artUrl}}||{{position}}||{{mpris:length}}"
                ]
                res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=1.5)
                if res.returncode == 0 and res.stdout.strip():
                    parts = res.stdout.strip().split("||")
                    while len(parts) < 7:
                        parts.append("")
                    status, title, artist, album, art_url, pos_str, len_str = parts[:7]

                    pos = 0.0
                    if pos_str:
                        try:
                            val = float(pos_str)
                            pos = val / 1_000_000.0 if val > 100_000 else val
                        except ValueError:
                            pos = 0.0

                    length = 0.0
                    if len_str:
                        try:
                            val = float(len_str)
                            length = val / 1_000_000.0 if val > 100_000 else val
                        except ValueError:
                            length = 0.0

                    with self.meta_lock:
                        self.player_meta = {
                            "status": status or "Playing",
                            "title": title or "Unknown Title",
                            "artist": artist or "Unknown Artist",
                            "album": album or "",
                            "art_url": art_url,
                            "position": pos,
                            "length": length,
                            "last_updated": time.time()
                        }

                    # Update lyrics lookup if track changed
                    if title:
                        self.lyrics_mgr.update_track(title, artist)

                    # Fetch and extract palette if art changed
                    if art_url and art_url != self.last_art_url:
                        self.last_art_url = art_url
                        threading.Thread(target=self._process_album_art, args=(art_url,), daemon=True).start()

                else:
                    with self.meta_lock:
                        self.player_meta["status"] = "Stopped"
            except Exception:
                pass
            time.sleep(0.4)

    def _process_album_art(self, art_url):
        try:
            data = None
            if art_url.startswith("file://"):
                local_path = art_url[7:]
                if os.path.exists(local_path):
                    with open(local_path, "rb") as f:
                        data = f.read()
            elif art_url.startswith("http://") or art_url.startswith("https://"):
                req = urllib.request.Request(art_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=3) as resp:
                    data = resp.read()

            if data:
                img = Image.open(io.BytesIO(data)).convert("RGB")
                img.save(COVER_CACHE_PATH, "JPEG")
                self.cover_ready = True

                # Extract vibrant palette
                img_small = img.resize((100, 100))
                palette_img = img_small.quantize(colors=24)
                palette = palette_img.getpalette()[: 24 * 3]
                raw_colors = [tuple(palette[i : i + 3]) for i in range(0, len(palette), 3)]

                vibrant = []
                for r, g, b in raw_colors:
                    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
                    if 0.15 <= l <= 0.85 and s >= 0.18:
                        vibrant.append((r, g, b, l, s, h))

                if not vibrant:
                    for r, g, b in raw_colors:
                        h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
                        if 0.10 <= l <= 0.90:
                            vibrant.append((r, g, b, l, s, h))

                if vibrant:
                    vibrant.sort(key=lambda c: c[3])
                    sorted_colors = [(c[0], c[1], c[2]) for c in vibrant]
                    result = []
                    for i in range(8):
                        idx = (i / 7.0) * (len(sorted_colors) - 1)
                        lower = int(idx)
                        upper = min(lower + 1, len(sorted_colors) - 1)
                        t = idx - lower
                        c1 = sorted_colors[lower]
                        c2 = sorted_colors[upper]
                        r = int(c1[0] * (1 - t) + c2[0] * t)
                        g = int(c1[1] * (1 - t) + c2[1] * t)
                        b = int(c1[2] * (1 - t) + c2[2] * t)
                        result.append((r, g, b))
                    self.album_palette = result
        except Exception:
            pass

    def _start_cava(self):
        self._stop_cava()
        self.num_bars = max(10, (self.term_w - 4) // 2)
        conf_path = f"/tmp/cava_dash_{os.getpid()}.conf"
        conf = f"""
[general]
framerate = 60
bars = {self.num_bars}
bar_width = 1
bar_spacing = 1
autosens = 1
sensitivity = {self.sensitivity}
lower_cutoff_freq = 50
higher_cutoff_freq = 12000

[input]
method = pulse
source = auto

[output]
method = raw
raw_target = /dev/stdout
data_format = binary
bit_format = 8bit

[smoothing]
monstercat = 1
waves = 1
noise_reduction = 60
"""
        with open(conf_path, "w") as f:
            f.write(conf)

        self.cava_proc = subprocess.Popen(
            ["cava", "-p", conf_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )

        with self.bars_lock:
            self.cava_bars = [0] * self.num_bars

        self.cava_thread = threading.Thread(target=self._cava_reader_worker, daemon=True)
        self.cava_thread.start()

    def _stop_cava(self):
        if self.cava_proc:
            try:
                self.cava_proc.terminate()
                self.cava_proc.wait(timeout=0.5)
            except Exception:
                pass
            self.cava_proc = None

    def _cava_reader_worker(self):
        proc = self.cava_proc
        num = self.num_bars
        while self.running and proc and proc.poll() is None:
            try:
                data = proc.stdout.read(num)
                if not data or len(data) != num:
                    time.sleep(0.01)
                    continue
                with self.bars_lock:
                    self.cava_bars = list(data)
            except Exception:
                break

    def get_active_palette(self):
        name = THEME_NAMES[self.theme_index]
        if name == "Dynamic Album":
            return self.album_palette
        elif name == "Rainbow Flow":
            pal = []
            for i in range(8):
                hue = ((self.rainbow_step * 3) + (i * 25)) % 360 / 360.0
                r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 0.95)
                pal.append((int(r * 255), int(g * 255), int(b * 255)))
            return pal
        else:
            return THEMES.get(name, THEMES["Cyberpunk"])

    def _format_time(self, seconds):
        if seconds <= 0:
            return "00:00"
        m, s = divmod(int(seconds), 60)
        return f"{m:02d}:{s:02d}"

    def render_frame(self):
        w, h = self.term_w, self.term_h
        palette = self.get_active_palette()
        theme_name = THEME_NAMES[self.theme_index]

        with self.meta_lock:
            meta = dict(self.player_meta)

        status_icon = "▶" if meta["status"].lower() == "playing" else "⏸"
        if meta["status"].lower() == "stopped":
            status_icon = "⏹"

        # Calculate live elapsed progress
        elapsed = meta["position"]
        if meta["status"].lower() == "playing":
            elapsed += (time.time() - meta["last_updated"])
        length = meta["length"]
        if length > 0 and elapsed > length:
            elapsed = length

        # Query active subtitle
        curr_sub, next_sub = self.lyrics_mgr.get_subtitle(elapsed)

        buf = ["\033[H"]  # Home cursor

        border_c = palette[3]
        accent_c = palette[6]
        lyric_c = palette[7]
        sub_c = (160, 165, 180)
        dim_c = (120, 125, 140)
        text_c = (240, 240, 245)

        def rgb_fg(c):
            return f"\033[38;2;{c[0]};{c[1]};{c[2]}m"

        rst = "\033[0m"

        card_w = min(max(30, w - 2), 78)
        left_margin = max(0, (w - card_w) // 2)
        inner_w = card_w - 2

        # 1. Header border
        buf.append(f"{' ' * left_margin}{rgb_fg(border_c)}╭{'─' * inner_w}╮{rst}\033[K\n")

        # 2. Row 1: Now Playing + Title
        status_icon = "▶" if meta["status"].lower() == "playing" else "⏸"
        if meta["status"].lower() == "stopped":
            status_icon = "⏹"

        avail_title_w = inner_w - (1 + char_width(status_icon) + 1) - 1
        title_text = truncate_str_vis(meta["title"], max(6, avail_title_w))
        row1_inner = f" {status_icon} \033[1m{title_text}\033[22m"
        buf.append(make_card_row(left_margin, card_w, rgb_fg(accent_c) + row1_inner + rst, border_c))

        # 3. Row 2: Artist & Album (or status / launcher banner)
        banner_active = bool(self.status_banner and time.time() < self.status_banner_time)
        if banner_active:
            banner_text = truncate_str_vis(self.status_banner, max(6, inner_w - 6))
            row2_inner = f"   {rgb_fg(palette[6])}⚡ {banner_text}{rst}"
        elif meta["status"].lower() == "stopped":
            stopped_msg = truncate_str_vis("Press 's' for Spotify  |  'y' for YouTube Music", max(6, inner_w - 6))
            row2_inner = f"   {rgb_fg(palette[2])}{stopped_msg}{rst}"
        else:
            artist_text = meta["artist"]
            if meta["album"]:
                artist_text += f"  •  {meta['album']}"
            artist_text = truncate_str_vis(artist_text, max(6, inner_w - 6))
            row2_inner = f"   {rgb_fg(sub_c)}{artist_text}{rst}"
        buf.append(make_card_row(left_margin, card_w, row2_inner, border_c))

        # 4. Row 3: Progress Bar
        time_str_left = self._format_time(elapsed)
        time_str_right = self._format_time(length) if length > 0 else "--:--"
        bar_avail = inner_w - (len(time_str_left) + len(time_str_right) + 7)
        if bar_avail >= 6:
            progress_ratio = min(1.0, max(0.0, elapsed / length)) if length > 0 else 0.0
            usable_bar = bar_avail - 1
            filled_len = int(usable_bar * progress_ratio)
            empty_len = usable_bar - filled_len
            prog_bar = (
                rgb_fg(accent_c) + "━" * filled_len +
                rgb_fg((255, 255, 255)) + "●" +
                rgb_fg((70, 75, 90)) + "─" * empty_len + rst
            )
            row3_inner = f"   {rgb_fg(text_c)}{time_str_left}{rst}  {prog_bar}  {rgb_fg(sub_c)}{time_str_right}{rst}"
        else:
            row3_inner = " "
        buf.append(make_card_row(left_margin, card_w, row3_inner, border_c))

        header_rows = 6

        # 5. Synchronized Subtitles Section (if enabled)
        if self.show_lyrics:
            header_rows += 3
            buf.append(f"{' ' * left_margin}{rgb_fg(border_c)}├{'─' * inner_w}┤{rst}\033[K\n")

            # Active Subtitle Line
            disp_sub = curr_sub or "♪  ♫  ♪"
            disp_sub_clean = truncate_str_vis(disp_sub, max(6, inner_w - 6))
            row_sub_inner = f"  {rgb_fg(lyric_c)}\033[1m♪ {disp_sub_clean}\033[22m{rst}"
            buf.append(make_card_row(left_margin, card_w, row_sub_inner, border_c))

            # Upcoming Subtitle Line (dimmed preview)
            disp_nxt = next_sub or ""
            disp_nxt_clean = truncate_str_vis(disp_nxt, max(6, inner_w - 6))
            row_nxt_inner = f"    {rgb_fg(dim_c)}{disp_nxt_clean}{rst}"
            buf.append(make_card_row(left_margin, card_w, row_nxt_inner, border_c))

        # 6. Controls and Status row
        buf.append(f"{' ' * left_margin}{rgb_fg(border_c)}├{'─' * inner_w}┤{rst}\033[K\n")
        header_rows += 1

        ctrl_text = f" [Theme: {theme_name}]"
        is_stopped = (meta["status"].lower() == "stopped")
        if is_stopped:
            options = [
                "s: Spotify | y: YouTube | Space: Play | t: Theme | q: Quit ",
                "s: Spotify | y: YouTube | Space: Play | q: Quit ",
                "s: Spotify | y: YouTube | q: Quit ",
                "s: Spotify | q: Quit ",
                "q: Quit "
            ]
        else:
            options = [
                "Space: Pause | s: Spotify | l: Lyrics | n: Next | t: Theme | q: Quit ",
                "Space: Pause | s: Spotify | l: Lyrics | n: Next | q: Quit ",
                "Space: Pause | s: Spotify | l: Lyrics | q: Quit ",
                "Space: Pause | s: Spotify | q: Quit ",
                "Space: Pause | q: Quit ",
                "q: Quit "
            ]

        chosen_keys = options[-1]
        for opt in options:
            if str_vis_width(ctrl_text) + str_vis_width(opt) <= inner_w:
                chosen_keys = opt
                break

        if str_vis_width(ctrl_text) + str_vis_width(chosen_keys) > inner_w:
            ctrl_text = truncate_str_vis(ctrl_text, max(4, inner_w - str_vis_width(chosen_keys) - 1))

        space_pad = max(0, inner_w - str_vis_width(ctrl_text) - str_vis_width(chosen_keys))
        ctrl_inner = f"{rgb_fg(palette[4])}{ctrl_text}{rst}{' ' * space_pad}{rgb_fg(sub_c)}{chosen_keys}{rst}"
        buf.append(make_card_row(left_margin, card_w, ctrl_inner, border_c))

        # 7. Card Bottom border
        buf.append(f"{' ' * left_margin}{rgb_fg(border_c)}╰{'─' * inner_w}╯{rst}\033[K\n")

        # 8. Visualizer Section
        vis_height = max(4, h - header_rows - 2)

        with self.bars_lock:
            bars = list(self.cava_bars)

        if not bars:
            bars = [0] * self.num_bars

        # Precalculate interpolated colors for each row
        row_colors = []
        for r in range(vis_height):
            t = 1.0 - (r / max(1, vis_height - 1))
            idx = t * 7.0
            lower = int(idx)
            upper = min(lower + 1, 7)
            frac = idx - lower
            c1 = palette[lower]
            c2 = palette[upper]
            cr = int(c1[0] * (1 - frac) + c2[0] * frac)
            cg = int(c1[1] * (1 - frac) + c2[1] * frac)
            cb = int(c1[2] * (1 - frac) + c2[2] * frac)
            row_colors.append((cr, cg, cb))

        bar_sub_heights = [int((b / 255.0) * (vis_height * 8)) for b in bars]
        total_bars_width = len(bars) * 2 - 1
        vis_left_pad = max(0, (w - total_bars_width) // 2)

        for row in range(vis_height):
            row_from_bottom = (vis_height - 1) - row
            row_base_sub = row_from_bottom * 8

            line = [" " * vis_left_pad]
            c = row_colors[row]
            line.append(rgb_fg(c))

            for sh in bar_sub_heights:
                if sh >= row_base_sub + 8:
                    line.append("█ ")
                elif sh > row_base_sub:
                    char_idx = sh - row_base_sub
                    line.append(BLOCK_CHARS[char_idx] + " ")
                else:
                    line.append("  ")

            line.append(rst)
            buf.append("".join(line) + "\033[K\n")

        # Bottom resting baseline
        buf.append(" " * vis_left_pad + rgb_fg(palette[0]) + "─" * total_bars_width + rst + "\033[K\033[J")

        sys.stdout.write("".join(buf))
        sys.stdout.flush()

    def handle_key(self, ch):
        if ch in ("q", "Q", "\x03"):
            self.running = False
        elif ch in ("s", "S"):
            self.launch_player("spotify")
        elif ch in ("y", "Y"):
            self.launch_player("youtube")
        elif ch == " ":
            subprocess.run(["playerctl", "play-pause"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif ch in ("n", "N"):
            subprocess.run(["playerctl", "next"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif ch in ("p", "P"):
            subprocess.run(["playerctl", "previous"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif ch in ("l", "L"):
            self.show_lyrics = not self.show_lyrics
        elif ch in ("t", "T"):
            self.theme_index = (self.theme_index + 1) % len(THEME_NAMES)
        elif ch in ("+", "="):
            self.sensitivity = min(300, self.sensitivity + 15)
            self._start_cava()
        elif ch in ("-", "_"):
            self.sensitivity = max(20, self.sensitivity - 15)
            self._start_cava()

    def run(self):
        old_settings = termios.tcgetattr(sys.stdin)
        try:
            tty.setcbreak(sys.stdin.fileno())
            sys.stdout.write("\033[?1049h\033[?25l")
            sys.stdout.flush()

            self._start_cava()

            def on_resize(signum, frame):
                self.term_w, self.term_h = shutil.get_terminal_size((80, 24))
                sys.stdout.write("\033[2J")
                sys.stdout.flush()
                self._start_cava()

            signal.signal(signal.SIGWINCH, on_resize)

            target_frame_time = 1.0 / 60.0

            while self.running:
                start_time = time.time()

                rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
                if rlist:
                    ch = sys.stdin.read(1)
                    self.handle_key(ch)

                if not self.running:
                    break

                self.rainbow_step += 1
                self.render_frame()

                elapsed = time.time() - start_time
                sleep_time = max(0.005, target_frame_time - elapsed)
                time.sleep(sleep_time)

        finally:
            self._stop_cava()
            sys.stdout.write("\033[?25h\033[?1049l\033[0m")
            sys.stdout.flush()
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_settings)
            print("CAVA Player closed.")

def main():
    dashboard = MusicDashboard()
    dashboard.run()

if __name__ == "__main__":
    main()
