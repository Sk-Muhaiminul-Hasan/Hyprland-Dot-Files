#!/usr/bin/env bash
pkill -x waybar || true
if [[ -f /tmp/waybar_media_card.pid ]]; then
    kill "$(cat /tmp/waybar_media_card.pid)" 2>/dev/null || true
    rm -f /tmp/waybar_media_card.pid
fi
sleep 0.15
waybar >/dev/null 2>&1 &
LD_PRELOAD=/usr/lib/libgtk-layer-shell.so python3 "$HOME/.config/waybar/scripts/media-card.py" >/tmp/waybar_media_card.log 2>&1 &
