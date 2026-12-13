#!/usr/bin/env bash
# Launch the Apple Liquid Glass Horizontal Carousel Theme & Wallpaper Switcher
# (Pressing SUPER+T while already open toggles it closed cleanly.)
# Pass --rofi to fall back to the Rofi list/grid picker.

set -euo pipefail

exec python3 "$HOME/.config/themes/scripts/theme-carousel.py" "$@"
