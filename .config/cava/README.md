# 🎵 CAVA Enhanced Setup

An upgraded, aesthetic audio visualizer experience featuring **Now-Playing Song Metadata**, **Dynamic Album-Art Color Morphing**, **Monstercat Wave Smoothing**, **Live Hot-Reloading**, and an **Interactive Terminal Music Dashboard**.

---

## ⚡ Quick Start

### 1. Interactive Music Dashboard (`cava-player`)
Run the all-in-one music dashboard combining live song details and the CAVA spectrum:
```bash
cava-player
```
- **Live Song Info**: Track title, artist, album, play/pause status.
- **Synchronized Subtitles / Lyrics**: Real-time karaoke lyrics matching current playback position (offline `.lrc` + auto-cached).
- **Dynamic Progress Bar**: `01:42 ━━━━━━━━●────────── 04:02`
- **Album Cover Art**: Displays in Kitty terminal via terminal graphics protocol.
- **Embedded CAVA Visualizer**: Ultra-smooth sub-character Unicode bars (` `, `▂`, `▃`, ..., `█`).
- **Interactive Controls**:
  - `s`     : Launch Spotify (spawns detached in background)
  - `y`     : Open YouTube Music in default browser
  - `Space` : Play / Pause
  - `n` / `p` : Next / Previous song
  - `l`     : Toggle Subtitles (On / Off)
  - `t`     : Cycle color theme (Dynamic Album, Cyberpunk, Tokyo Night, Synthwave, Aurora, Blood Moon, Rainbow Flow)
  - `+` / `-`: Increase / Decrease visualizer sensitivity
  - `q`     : Quit cleanly

---

### 2. Standalone CAVA with Monstercat Waves (`cava`)
Run standard CAVA with upgraded 60 FPS, silky Monstercat wave physics, and 8-color neon gradient:
```bash
cava
```

---

### 3. Dynamic Album-Art Color Sync (`cava-autocolor`)
Automatically extract dominant vibrant colors from whatever song is playing in Spotify (or any MPRIS player) and update CAVA's colors live on the fly:

- **Run once on current song:**
  ```bash
  cava-autocolor
  ```
- **Run continuously as background daemon:**
  ```bash
  cava-autocolor --daemon
  ```
- **Rainbow hue cycle mode:**
  ```bash
  cava-autocolor --cycle
  ```
- **Enable as systemd user service (auto-starts on login):**
  ```bash
  systemctl --user enable --now cava-autocolor
  ```

---

### 4. Hot-Swap Themes Instantly (`cava-theme`)
Change CAVA's color theme without restarting CAVA:
```bash
# List available themes
cava-theme list

# Apply a specific theme
cava-theme cyberpunk
cava-theme tokyo_night
cava-theme synthwave
cava-theme aurora_borealis
cava-theme blood_moon
cava-theme catppuccin_mocha

# Cycle to the next theme
cava-theme next
```

---

## 🎨 Included Themes

| Theme | Colors | Vibe |
|---|---|---|
| **Cyberpunk** | Cyan `#00f0ff` → Purple `#7000ff` → Hot Pink `#ff0055` | High-voltage neon outrun |
| **Tokyo Night** | Indigo `#3d59a1` → Teal `#2ac3de` → Coral `#f7768e` | Sleek Japanese aesthetic |
| **Synthwave** | Midnight `#2b1055` → Magenta `#d9257a` → Sunset `#ffe066` | 80s retro sunset |
| **Aurora Borealis** | Deep Sea `#0b3c5d` → Arctic Teal `#02c39a` → Mint `#b7e4c7` | Northern lights wave |
| **Blood Moon** | Dark Crimson `#4a0e17` → Bright Scarlet `#e63946` → Soft Pink | Dark, aggressive, fiery |
| **Catppuccin Mocha** | Sapphire `#89b4fa` → Lavender `#b4befe` → Peach `#fab387` | Soft pastel harmony |
| **Dynamic** | Auto-generated from current Spotify album art | Matched to your music |
