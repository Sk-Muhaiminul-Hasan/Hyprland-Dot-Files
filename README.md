# Hyprland Liquid Glass Dotfiles

A cohesive **Apple Liquid Glass** Hyprland desktop rice featuring a custom **60 FPS Horizontal Carousel Theme & Wallpaper Switcher**, a **Waybar Dynamic Island + Hover Media Card**, live zero-flicker color synchronization across **Hyprland, Waybar, Rofi, SwayNC, Nautilus (GTK4/Libadwaita), Dolphin (Qt6/KDE)**, and an auto-colored **Cava** audio visualizer.

![Desktop Overview](./screenshots/desktop-overview.png)

---

## Highlights & Screenshots

### 1. Custom Horizontal Carousel Theme & Wallpaper Switcher (`SUPER + T`)
A native frosted-glass **GTK3 + `gtk-layer-shell` + Cairo** horizontal slider (`~/.config/themes/scripts/theme-carousel.py`) backed by a Python + Pillow dynamic color engine (`~/.config/themes/scripts/theme-apply.py`):

* **Two-Step Coverflow Slider:**
  * **Step 1 — Themes Carousel:** Slide left/right through curated and custom themes with 16:9 rectangular previews (enlarged glowing center card, smaller left/right cards, peeking edges) and live search filtering.
  * **Step 2 — Wallpaper Preview Slider:** Press `Enter` (or click the center theme) to slide smoothly through every wallpaper inside that theme folder using cached `440×248` previews (`~/.cache/theme-thumbs/`).
* **Auto-Discovered Custom Themes:** Drop any new folder of wallpapers into `~/Pictures/Wallpapers/themes/<your-theme>/` and it automatically appears in the carousel — extracting a high-contrast matching palette from whichever wallpaper you pick.
* **Curated Themes Included:** `Catppuccin Mocha`, `Tokyo Night`, `Everforest`, `Gruvbox Dark`, `Nord`, `Rose Pine`, plus `Auto Wallpaper` (dynamic).
* **Live Full-Desktop Sync:** Updates Hyprland borders/shadows, Waybar, SwayNC, Rofi, Wi-Fi menu, GTK3/GTK4 (**Nautilus**), and Qt6/KDE (**Dolphin**) in one step.

| Themes Carousel (Step 1) | Wallpaper Preview Slider (Step 2) |
| :---: | :---: |
| ![Themes Carousel](./screenshots/theme-carousel.png) | ![Wallpaper Carousel](./screenshots/wallpaper-carousel.png) |

---

### 2. Waybar Dynamic Island & Hover Media Card
A custom Apple-inspired center pill (`~/.config/waybar/scripts/dynamic-island.py`) paired with a standalone frosted-glass floating **Hover Media Card** (`~/.config/waybar/scripts/media-card.py`):

* **Dynamic Island States:**
  * **Idle:** Clean compact pill showing time & date.
  * **Playing / Paused:** Morphs smoothly to show animated equalizer bars (`▁▃▆`) and active MPRIS track info (Spotify, YouTube Music, Brave, MPV, VLC, etc.).
  * **Transient Events:** Briefly announces actions like theme/wallpaper switches before returning to its normal state.
* **Hover Media Card:** Hovering the center Dynamic Island pill reveals a blurred frosted-glass Now Playing card with album art, seekable progress bar, and playback controls — live-synced with your active theme palette via `SIGUSR2`.

![Dynamic Island & Hover Media Card](./screenshots/dynamic-island.png)

---

### 3. Themed File Managers — Nautilus (GTK4) & Dolphin (Qt6/KDE)
Both GTK4/Libadwaita and Qt6/KDE apps follow your active theme automatically:

* **Nautilus (`SUPER + E`):** Styled with dynamic Libadwaita CSS variables (`~/.config/gtk-4.0/gtk.css`) and subtle translucent backgrounds that pick up Hyprland's Liquid Glass blur while keeping text and thumbnails razor sharp.
* **Dolphin & Qt6 Apps:** Styled via auto-generated `qt6ct` palettes (`~/.config/qt6ct/colors/active.conf`) and `~/.config/kdeglobals` (`Fusion` style + `breeze-dark` icons).

![Themed Nautilus & File Manager](./screenshots/nautilus-glass.png)

---

### 4. SwayNC Notification Center, Rofi & Cava Visualizer
* **SwayNC (`SUPER + N`) & Rofi (`SUPER + R` / Wi-Fi menu):** Translucent glass surfaces synced to the active accent and surface palette.
* **Kitty & Cava:** GPU-accelerated Kitty terminal paired with auto-colored Cava (`cava-autocolor.py`, `cava-player.py`, `cava-theme.py`).

| SwayNC & Rofi | Kitty & Cava Visualizer |
| :---: | :---: |
| ![SwayNC & Rofi](./screenshots/swaync-rofi.png) | ![Kitty & Cava](./screenshots/cava-kitty.png) |

---

## Repository Structure

```text
.
├── README.md
├── install.sh                   # Automated backup + install script
├── .gitignore
├── screenshots/                 # Reference screenshots for README.md
├── hyprlogin/                   # Optional greetd / Hyprland greeter config
└── .config/
    ├── hypr/                    # Hyprland Lua config (hyprland.lua) + dynamic theme-colors.lua
    ├── waybar/                  # Liquid Glass Waybar + Dynamic Island & Hover Media Card
    ├── themes/                  # Theme engine, Carousel UI, and curated theme.json palettes
    ├── rofi/                    # Rofi launcher, Wi-Fi menu, and fallback Rofi theme/wallpaper grids
    ├── swaync/                  # Notification center config & dynamic colors
    ├── waypaper/                # Waypaper config hooked to dynamic color extraction
    ├── networkmanager-dmenu/    # Rofi-styled Wi-Fi menu config
    ├── kitty/                   # Kitty terminal config
    ├── cava/                    # Cava audio visualizer + auto-color & player scripts
    ├── gtk-3.0/                 # GTK3 settings & dynamic color overrides
    ├── gtk-4.0/                 # GTK4 / Libadwaita (Nautilus) settings & glass theme overrides
    ├── qt6ct/                   # Qt6CT configuration & dynamic color scheme
    ├── kdeglobals               # KDE Frameworks / Dolphin dynamic color scheme
    ├── environment.d/           # Session env (QT_QPA_PLATFORMTHEME=qt6ct)
    ├── nwg-look/                # GTK look settings
    ├── xsettingsd/              # XWayland GTK settings daemon
    └── swappy/                  # Screenshot annotation config
```

---

## Dependencies (Arch / CachyOS)

```bash
# Core desktop & utilities
sudo pacman -S hyprland waybar rofi swaync waypaper nautilus gvfs kitty cava \
  qt6ct nwg-look xsettingsd swappy playerctl brightnessctl libnotify networkmanager

# Python & GTK layer-shell bindings (for Carousel Switcher, Dynamic Island, Hover Media Card)
sudo pacman -S python python-pillow python-gobject python-cairo gtk3 gtk-layer-shell

# Fonts & base icon/GTK themes
sudo pacman -S ttf-meslo-nerd adw-gtk-theme breeze-icons papirus-icon-theme
```

> **Note:** Also install **`awww`** (wallpaper daemon with smooth transitions) and **`networkmanager-dmenu`** from the AUR / CachyOS repos if not already present, and ensure your Hyprland installation supports Lua config (`hyprland.lua`).

---

## Installation

1. **Clone the repository:**
   ```bash
   git clone <repository-url>
   cd Config
   ```

2. **Run the installer** *(automatically backs up any existing `~/.config/*` folders before copying)*:
   ```bash
   chmod +x install.sh
   ./install.sh
   ```

3. **Add your wallpapers:**
   Drop `.png`, `.jpg`, `.jpeg`, `.webp`, or `.gif` images into `~/Pictures/Wallpapers/themes/<theme-name>/`:
   ```bash
   # Curated starter folders (created automatically by install.sh):
   ~/Pictures/Wallpapers/themes/catppuccin-mocha/
   ~/Pictures/Wallpapers/themes/tokyo-night/
   ~/Pictures/Wallpapers/themes/everforest/
   ~/Pictures/Wallpapers/themes/gruvbox-dark/
   ~/Pictures/Wallpapers/themes/nord/
   ~/Pictures/Wallpapers/themes/rose-pine/
   ~/Pictures/Wallpapers/themes/auto-wallpaper/

   # Or create any custom folder — auto-discovered with dynamic color extraction:
   mkdir -p ~/Pictures/Wallpapers/themes/my-custom-theme
   ```

4. **Pre-warm carousel thumbnails (optional, makes first launch instant):**
   ```bash
   python3 ~/.config/themes/scripts/theme-apply.py --prewarm-thumbs
   ```

5. **Optional — Greetd Login Manager (`hyprlogin/`):**
   ```bash
   sudo cp hyprlogin/greetd-config.toml /etc/greetd/config.toml
   sudo mkdir -p /usr/share/hyprlogin
   sudo cp hyprlogin/hyprland-greeter.conf /usr/share/hyprlogin/
   sudo systemctl enable greetd.service
   ```

---

## Keybindings

| Shortcut | Action |
| :--- | :--- |
| `SUPER + T` | Open / toggle **Horizontal Carousel Theme & Wallpaper Switcher** |
| `SUPER + SHIFT + T` | Cycle wallpaper inside the active theme |
| `SUPER + W` | Open **Waypaper** (auto-extracts matching colors on selection) |
| `SUPER + E` | Open **Nautilus** file manager |
| `SUPER + Q` | Open **Kitty** terminal |
| `SUPER + B` | Open **Brave** browser |
| `SUPER + R` | Open **Rofi** application launcher |
| `SUPER + N` | Toggle **SwayNC** notification center |
| `SUPER + SHIFT + W` | Reload **Waybar** + Dynamic Island + Media Card |
| `SUPER + C` | Close active window |
| `SUPER + V` | Toggle floating window |
| `SUPER + F` | Toggle fullscreen |
| `SUPER + 1–9, 0` | Switch workspace (`+ SHIFT` to move window) |
| `SUPER + S` | Toggle scratchpad (`special:magic`) |

### Carousel Switcher Controls (`SUPER + T`)
* **`←` / `→`** (`h`/`l`, **Mouse Scroll**, or **Click side cards**) → Slide smoothly left/right
* **Type anywhere** → Live-filter themes or wallpapers
* **`Enter` / Click center card** → Step 1: browse theme wallpapers · Step 2: apply theme + wallpaper
* **`Shift + Enter`** → Step 1: quick-apply theme · Step 2: apply palette only (keep current wallpaper)
* **`Esc`** → Step 2: back to Themes · Step 1: close
