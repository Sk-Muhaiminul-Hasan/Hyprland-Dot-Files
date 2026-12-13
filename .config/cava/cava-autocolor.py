#!/usr/bin/env python3
"""
cava-autocolor.py
Automatically extracts color palettes from currently playing music (Spotify / MPRIS)
and updates CAVA's theme live on the fly!
"""

import sys
import os
import time
import argparse
import subprocess
import urllib.request
import io
import colorsys
from pathlib import Path
from PIL import Image

CAVA_DIR = Path.home() / ".config" / "cava"
THEMES_DIR = CAVA_DIR / "themes"
DYNAMIC_THEME = THEMES_DIR / "dynamic"
CONFIG_FILE = CAVA_DIR / "config"
COVER_CACHE = Path("/tmp/cava_current_cover.jpg")

FALLBACK_PALETTE = [
    (0, 240, 255),
    (0, 191, 255),
    (77, 98, 255),
    (112, 0, 255),
    (160, 0, 255),
    (208, 0, 176),
    (255, 0, 127),
    (255, 0, 85),
]

def rgb_to_hex(rgb):
    return f"#{int(rgb[0]):02x}{int(rgb[1]):02x}{int(rgb[2]):02x}"

def hex_to_rgb(hex_str):
    hex_str = hex_str.lstrip('#')
    return tuple(int(hex_str[i:i+2], 16) for i in (0, 2, 4))

def get_player_metadata():
    """Returns dict of title, artist, album, art_url, status"""
    try:
        cmd = [
            "playerctl", "metadata",
            "--format",
            "{{status}}||{{title}}||{{artist}}||{{album}}||{{mpris:artUrl}}"
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        parts = res.stdout.strip().split("||")
        while len(parts) < 5:
            parts.append("")
        return {
            "status": parts[0],
            "title": parts[1] or "Unknown Title",
            "artist": parts[2] or "Unknown Artist",
            "album": parts[3] or "Unknown Album",
            "art_url": parts[4]
        }
    except Exception:
        return None

def fetch_album_art(art_url):
    """Downloads or reads album art and caches it to COVER_CACHE"""
    if not art_url:
        return None
    try:
        if art_url.startswith("file://"):
            local_path = art_url[7:]
            if os.path.exists(local_path):
                img = Image.open(local_path).convert("RGB")
                img.save(COVER_CACHE, "JPEG")
                return COVER_CACHE
        elif art_url.startswith("http://") or art_url.startswith("https://"):
            req = urllib.request.Request(art_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = resp.read()
            img = Image.open(io.BytesIO(data)).convert("RGB")
            img.save(COVER_CACHE, "JPEG")
            return COVER_CACHE
    except Exception as e:
        # Silently fail if network issue
        return None
    return None

def extract_palette(image_path, num_colors=8):
    """Extracts a vibrant, harmonious 8-color gradient palette from an image"""
    if not image_path or not os.path.exists(image_path):
        return FALLBACK_PALETTE

    try:
        img = Image.open(image_path).convert("RGB")
        img = img.resize((100, 100))
        palette_img = img.quantize(colors=24)
        palette = palette_img.getpalette()[: 24 * 3]
        raw_colors = [tuple(palette[i : i + 3]) for i in range(0, len(palette), 3)]

        vibrant = []
        for r, g, b in raw_colors:
            h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            # Filter out extreme darks, lights, and washed-out grays
            if 0.15 <= l <= 0.85 and s >= 0.18:
                vibrant.append((r, g, b, l, s, h))

        if not vibrant:
            # Fall back to colors with less strict saturation
            for r, g, b in raw_colors:
                h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
                if 0.12 <= l <= 0.88:
                    vibrant.append((r, g, b, l, s, h))

        if not vibrant:
            return FALLBACK_PALETTE

        # Sort from darkest/deepest to brightest for natural upward visualizer gradient
        vibrant.sort(key=lambda c: c[3]) # sort by lightness
        sorted_colors = [(c[0], c[1], c[2]) for c in vibrant]

        # Interpolate or extrapolate to get exactly num_colors
        result = []
        if len(sorted_colors) == 1:
            base = sorted_colors[0]
            for i in range(num_colors):
                factor = 0.5 + (0.5 * i / (num_colors - 1))
                result.append((int(base[0] * factor), int(base[1] * factor), int(base[2] * factor)))
            return result

        # Evenly sample along the sorted list
        for i in range(num_colors):
            idx = (i / (num_colors - 1)) * (len(sorted_colors) - 1)
            lower = int(idx)
            upper = min(lower + 1, len(sorted_colors) - 1)
            t = idx - lower
            c1 = sorted_colors[lower]
            c2 = sorted_colors[upper]
            r = int(c1[0] * (1 - t) + c2[0] * t)
            g = int(c1[1] * (1 - t) + c2[1] * t)
            b = int(c1[2] * (1 - t) + c2[2] * t)
            result.append((r, g, b))

        return result
    except Exception:
        return FALLBACK_PALETTE

def apply_theme(palette):
    """Writes the palette to ~/.config/cava/themes/dynamic and updates [color] in ~/.config/cava/config"""
    THEMES_DIR.mkdir(parents=True, exist_ok=True)
    hex_colors = [rgb_to_hex(c) for c in palette]

    color_section = f"""[color]
gradient = 1
gradient_color_1 = '{hex_colors[0]}'
gradient_color_2 = '{hex_colors[1]}'
gradient_color_3 = '{hex_colors[2]}'
gradient_color_4 = '{hex_colors[3]}'
gradient_color_5 = '{hex_colors[4]}'
gradient_color_6 = '{hex_colors[5]}'
gradient_color_7 = '{hex_colors[6]}'
gradient_color_8 = '{hex_colors[7]}'
"""

    with open(DYNAMIC_THEME, "w") as f:
        f.write(color_section)

    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r") as f:
            content = f.read()

        import re
        if "[color]" in content:
            new_content = re.sub(r'\[color\].*?(?=\n\[|\Z)', color_section.strip(), content, flags=re.DOTALL)
        else:
            new_content = content + "\n" + color_section

        with open(CONFIG_FILE, "w") as f:
            f.write(new_content)
    else:
        with open(CONFIG_FILE, "w") as f:
            f.write(color_section)

def send_notification(meta, cover_path):
    """Sends desktop notification via notify-send"""
    try:
        title = meta.get("title", "Now Playing")
        artist = meta.get("artist", "")
        album = meta.get("album", "")
        body = f"{artist}\n{album}" if album else artist

        cmd = ["notify-send", "-a", "CAVA Visualizer"]
        if cover_path and os.path.exists(cover_path):
            cmd.extend(["-i", str(cover_path)])
        else:
            cmd.extend(["-i", "audio-volume-high"])
        cmd.extend([title, body])
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except Exception:
        pass

def cycle_rainbow(step):
    """Generates an animated rainbow palette shifted by step"""
    palette = []
    for i in range(8):
        hue = ((step * 4) + (i * 25)) % 360 / 360.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 0.95)
        palette.append((int(r * 255), int(g * 255), int(b * 255)))
    return palette

def update_now(notify=True):
    meta = get_player_metadata()
    if meta and meta.get("art_url"):
        cover = fetch_album_art(meta["art_url"])
        palette = extract_palette(cover)
        apply_theme(palette)
        if notify:
            send_notification(meta, cover)
        print(f"Updated colors for: {meta['title']} — {meta['artist']}")
        return meta
    else:
        apply_theme(FALLBACK_PALETTE)
        print("No active player metadata, applied vibrant fallback theme.")
        return None

def main():
    parser = argparse.ArgumentParser(description="CAVA Dynamic Color & Song Sync")
    parser.add_argument("--daemon", "-d", action="store_true", help="Run continuously in background")
    parser.add_argument("--cycle", "-c", action="store_true", help="Continuously cycle smooth rainbow hues")
    parser.add_argument("--no-notify", action="store_true", help="Disable desktop notifications on song change")
    args = parser.parse_args()

    if args.cycle:
        print("Starting CAVA Rainbow Color-Cycle mode... Press Ctrl+C to exit.")
        step = 0
        try:
            while True:
                pal = cycle_rainbow(step)
                apply_theme(pal)
                step += 1
                time.sleep(0.2)
        except KeyboardInterrupt:
            print("\nExiting rainbow cycle.")
            return

    if not args.daemon:
        update_now(notify=not args.no_notify)
        return

    print("CAVA AutoColor Daemon started. Listening for song changes...")
    last_track = ""
    try:
        while True:
            meta = get_player_metadata()
            current_id = f"{meta.get('title', '')}-{meta.get('artist', '')}" if meta else ""
            if current_id and current_id != last_track:
                last_track = current_id
                cover = fetch_album_art(meta.get("art_url"))
                palette = extract_palette(cover)
                apply_theme(palette)
                if not args.no_notify:
                    send_notification(meta, cover)
                print(f"[♪] Now Playing: {meta.get('title')} - {meta.get('artist')}")
            time.sleep(1.5)
    except KeyboardInterrupt:
        print("\nCAVA AutoColor Daemon stopped.")

if __name__ == "__main__":
    main()
