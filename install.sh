#!/usr/bin/env bash
# Installer for Hyprland Apple Liquid Glass Dotfiles
# Safely backs up existing configs before installing into ~/.config/

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_CFG="$REPO_DIR/.config"
DEST_CFG="$HOME/.config"
BACKUP_DIR="$HOME/.config.backup-$(date +%Y%m%d-%H%M%S)"

echo "==> Installing Hyprland Liquid Glass dotfiles from: $REPO_DIR"
mkdir -p "$DEST_CFG"

# 1. Backup any existing target configs before overwriting
BACKED_UP=0
for item in "$SRC_CFG"/*; do
    name="$(basename "$item")"
    if [ -e "$DEST_CFG/$name" ] || [ -L "$DEST_CFG/$name" ]; then
        if [ "$BACKED_UP" -eq 0 ]; then
            mkdir -p "$BACKUP_DIR"
            echo "==> Backing up existing configs to: $BACKUP_DIR"
            BACKED_UP=1
        fi
        cp -a "$DEST_CFG/$name" "$BACKUP_DIR/$name"
    fi
done

# 2. Copy all .config folders & files cleanly (unlinking read-only gtk-4.0 symlinks if present)
rm -f "$DEST_CFG/gtk-4.0/gtk.css" "$DEST_CFG/gtk-4.0/gtk-dark.css" 2>/dev/null || true
cp -a "$SRC_CFG"/. "$DEST_CFG/"

# 3. Ensure all scripts are executable
chmod +x \
    "$DEST_CFG/waybar/launch.sh" \
    "$DEST_CFG/waybar/scripts/"*.py \
    "$DEST_CFG/themes/scripts/theme-apply.py" \
    "$DEST_CFG/themes/scripts/theme-carousel.py" \
    "$DEST_CFG/themes/scripts/theme-menu.sh" \
    "$DEST_CFG/cava/"*.py 2>/dev/null || true

# 4. Create starter wallpaper theme folders in ~/Pictures/Wallpapers/themes/
echo "==> Initializing wallpaper theme folders in ~/Pictures/Wallpapers/themes/..."
python3 "$DEST_CFG/themes/scripts/theme-apply.py" --init-dirs >/dev/null

# 5. Set Nautilus as default file manager & prefer dark mode for GTK4/Libadwaita
if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default org.gnome.Nautilus.desktop inode/directory 2>/dev/null || true
fi
if command -v gsettings >/dev/null 2>&1; then
    gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark' 2>/dev/null || true
fi

# 6. Apply starter theme so all generated color files (Waybar, Rofi, SwayNC, Hyprland, GTK3/4, Qt6/KDE) use your $HOME
echo "==> Generating initial theme colors (Catppuccin Mocha)..."
python3 "$DEST_CFG/themes/scripts/theme-apply.py" --theme catppuccin-mocha --no-notify || true

echo ""
echo "Done! Next steps:"
echo "  1. Drop wallpapers into ~/Pictures/Wallpapers/themes/<theme-name>/ (or create new custom folders)."
echo "  2. Optionally pre-warm preview thumbnails: python3 ~/.config/themes/scripts/theme-apply.py --prewarm-thumbs"
echo "  3. Log out and back in (or reload Hyprland) so QT_QPA_PLATFORMTHEME=qt6ct is active everywhere."
echo "  4. Press SUPER + T to launch the Horizontal Carousel Theme & Wallpaper Switcher!"
