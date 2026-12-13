#!/usr/bin/env python3
"""
cava-theme.py
Hot-swaps themes in CAVA live without restarting!
Usage:
  cava-theme list              List all available themes
  cava-theme <theme_name>      Apply a specific theme
  cava-theme next              Cycle to the next theme
"""

import sys
import os
import re
from pathlib import Path

CAVA_DIR = Path.home() / ".config" / "cava"
THEMES_DIR = CAVA_DIR / "themes"
CONFIG_FILE = CAVA_DIR / "config"

def list_themes():
    if not THEMES_DIR.exists():
        return []
    themes = [f.name for f in THEMES_DIR.iterdir() if f.is_file() and not f.name.startswith(".")]
    themes.sort()
    return themes

def apply_theme(name):
    theme_file = THEMES_DIR / name
    if not theme_file.exists():
        print(f"Theme '{name}' not found. Available themes: {', '.join(list_themes())}")
        return False

    with open(theme_file, "r") as f:
        theme_content = f.read().strip()

    if not CONFIG_FILE.exists():
        with open(CONFIG_FILE, "w") as f:
            f.write(theme_content + "\n")
        print(f"Applied theme: {name}")
        return True

    with open(CONFIG_FILE, "r") as f:
        content = f.read()

    # Extract only [color] block from theme if present
    if "[color]" in theme_content:
        color_block = theme_content
    else:
        color_block = "[color]\n" + theme_content

    # Clean out any buggy horizontal_gradient from theme before applying
    clean_lines = []
    for line in color_block.splitlines():
        if line.strip().startswith("horizontal_gradient") or line.strip().startswith("blend_direction"):
            continue
        clean_lines.append(line)
    clean_color_block = "\n".join(clean_lines)

    if "[color]" in content:
        new_content = re.sub(r'\[color\].*?(?=\n\[|\Z)', clean_color_block.strip(), content, flags=re.DOTALL)
    else:
        new_content = content + "\n\n" + clean_color_block

    with open(CONFIG_FILE, "w") as f:
        f.write(new_content)

    print(f"✨ Applied CAVA theme: {name}")
    return True

def cycle_next():
    themes = list_themes()
    if not themes:
        print("No themes available.")
        return
    # Read current colors to guess or cycle
    state_file = Path("/tmp/cava_last_theme.txt")
    last_idx = 0
    if state_file.exists():
        try:
            last_idx = int(state_file.read_text().strip())
        except ValueError:
            last_idx = 0
    next_idx = (last_idx + 1) % len(themes)
    state_file.write_text(str(next_idx))
    apply_theme(themes[next_idx])

def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        print("Available themes:")
        for t in list_themes():
            print(f"  • {t}")
        return

    cmd = args[0]
    if cmd == "list":
        print("Available themes:")
        for t in list_themes():
            print(f"  • {t}")
    elif cmd == "next":
        cycle_next()
    else:
        apply_theme(cmd)

if __name__ == "__main__":
    main()
