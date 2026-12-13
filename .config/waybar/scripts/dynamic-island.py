#!/usr/bin/env python3
"""
Waybar Dynamic Island Module (streaming JSON).

States:
  - event   : Transient morph (e.g. theme switch) from /tmp/waybar_island_event.json
  - playing : Active MPRIS playback with animated equalizer bars + track info + time
  - paused  : Paused MPRIS media with subtle indicator + time
  - idle    : Clean compact pill with time & date
"""

from __future__ import annotations

import datetime
import html
import json
import subprocess
import sys
import time
from pathlib import Path

EVENT_FILE = Path("/tmp/waybar_island_event.json")
EQ_FRAMES = ["▁▃▆", "▃▆▂", "▆▂▄", "▂▄▇", "▄▇▁", "▇▁▃"]


def trim(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def read_event() -> dict | None:
    if not EVENT_FILE.exists():
        return None
    try:
        data = json.loads(EVENT_FILE.read_text(encoding="utf-8"))
        if float(data.get("expires", 0)) > time.time():
            return data
    except Exception:
        return None
    return None


def get_media() -> dict | None:
    try:
        res = subprocess.run(
            [
                "playerctl",
                "metadata",
                "--format",
                "{{status}}||{{playerName}}||{{title}}||{{artist}}||{{album}}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=0.8,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        parts = res.stdout.strip().split("||")
        while len(parts) < 5:
            parts.append("")
        status, player, title, artist, album = parts[:5]
        if status not in {"Playing", "Paused"} or not title.strip():
            return None
        return {
            "status": status,
            "player": player.strip().title() or "Media",
            "title": title.strip(),
            "artist": artist.strip(),
            "album": album.strip(),
        }
    except Exception:
        return None


def build_payload(tick: int) -> dict:
    now = datetime.datetime.now()
    clock_str = now.strftime("%I:%M %p").lstrip("0")
    date_short = now.strftime("%a, %b %d")
    date_full = now.strftime("%A, %d %B %Y")

    # 1. Transient Event State
    ev = read_event()
    if ev:
        icon = html.escape(str(ev.get("icon", "󰏘")))
        msg = html.escape(trim(str(ev.get("text", "")), 34))
        return {
            "text": f"{icon}  <b>{msg}</b>",
            "tooltip": f"{msg}\n{date_full}",
            "class": "event",
        }

    # 2. Media State (Playing / Paused)
    media = get_media()
    if media:
        title = html.escape(trim(media["title"], 24))
        artist = html.escape(trim(media["artist"], 16)) if media["artist"] else ""
        label = f"{title} <span alpha='65%'>— {artist}</span>" if artist else title

        tooltip_lines = [
            f"{media['title']}",
            f"Artist: {media['artist']}" if media["artist"] else "",
            f"Album: {media['album']}" if media["album"] else "",
            f"Player: {media['player']} ({media['status']})",
            "",
            "Click: Play/Pause · Scroll: Prev/Next",
        ]
        tooltip = "\n".join(line for line in tooltip_lines if line is not None).strip()

        if media["status"] == "Playing":
            eq = EQ_FRAMES[tick % len(EQ_FRAMES)]
            return {
                "text": (
                    f"<span weight='bold'>{eq}</span>  {label}  "
                    f"<span alpha='55%'>·</span>  <span alpha='85%'>{clock_str}</span>"
                ),
                "tooltip": tooltip,
                "class": "playing",
            }

        return {
            "text": (
                f"󰏤  <span alpha='80%'>{title}</span>  "
                f"<span alpha='55%'>·</span>  <b>{clock_str}</b>"
            ),
            "tooltip": tooltip,
            "class": "paused",
        }

    # 3. Idle Compact Capsule
    return {
        "text": f"<b>{clock_str}</b>  <span alpha='55%'>·</span>  <span alpha='78%'>{date_short}</span>",
        "tooltip": f"{date_full}\nHover for media controls",
        "class": "idle",
    }


def main() -> int:
    if "--once" in sys.argv:
        print(json.dumps(build_payload(0)), flush=True)
        return 0

    tick = 0
    last_out = ""
    while True:
        payload = build_payload(tick)
        serialized = json.dumps(payload, ensure_ascii=False)
        if serialized != last_out:
            print(serialized, flush=True)
            last_out = serialized
        tick += 1
        time.sleep(0.45)


if __name__ == "__main__":
    raise SystemExit(main())
