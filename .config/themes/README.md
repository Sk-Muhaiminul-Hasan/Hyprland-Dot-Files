# Dynamic Theme & Wallpaper Switcher

## How It Works
- **`SUPER + T`** (or click **`󰏘`** on Waybar) opens the **Apple Liquid Glass Horizontal Carousel** (pressing **`SUPER + T`** again toggles it closed):
  1. **Themes Slider:** Slides left-to-right with 16:9 rectangular previews — the centered theme is enlarged and glowing, flanked by smaller left/right themes and peeking edges.
     - **`←` / `→`**, **Mouse Scroll**, or **clicking left/right cards** → slides smoothly left and right.
     - **Type anywhere** → live-filters themes by name.
     - **`Enter` / Click center card** → transitions straight into that theme's **Wallpapers Slider**.
     - **`Shift + Enter`** → quick-applies the theme immediately.
  2. **Wallpapers Slider:** Slides left-to-right through every wallpaper inside the chosen theme with enlarged rectangular center preview.
     - **`Enter` / Click center card** → applies the theme's colors (curated palette or dynamically extracted) + sets that exact wallpaper via `awww`.
     - **`Shift + Enter`** → applies only the theme's color palette without changing your current wallpaper.
     - **`Esc`** (or **`← Themes`** button) → slides back to the Themes Slider.

## Adding Wallpapers & Creating Custom Themes
All theme wallpaper folders live under **`~/Pictures/Wallpapers/themes/`**:

```bash
# Drop images into an existing theme folder
cp /path/to/wall.png ~/Pictures/Wallpapers/themes/tokyo-night/

# Or create any brand-new theme folder — auto-discovered automatically!
mkdir -p ~/Pictures/Wallpapers/themes/my-custom-theme
cp /path/to/wall1.jpg /path/to/wall2.png ~/Pictures/Wallpapers/themes/my-custom-theme/
```

- Folders matching a curated theme in `~/.config/themes/<name>/theme.json` use that curated color palette.
- Any other folder in `~/Pictures/Wallpapers/themes/` is automatically added as a **Dynamic** theme and extracts matching high-contrast colors from whichever wallpaper you pick.
- Rectangular `440×248` previews are cached automatically in `~/.cache/theme-thumbs/` (you can pre-warm all thumbnails anytime with `python3 ~/.config/themes/scripts/theme-apply.py --prewarm-thumbs`).

## Shortcuts
- **`SUPER + T`** or left-click **`󰏘`** on Waybar → Open / toggle Carousel Theme & Wallpaper Switcher
- **`SUPER + SHIFT + T`** or right-click **`󰏘`** → Cycle wallpaper in current theme
- **`SUPER + W`** → Open Waypaper
