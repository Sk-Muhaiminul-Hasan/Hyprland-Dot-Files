# Hyprland Dotfiles Setup

<!-- TODO: Add a screenshot of your desktop setup or link to a live landing page below -->
![Desktop Preview](./landing-page.png)
*Check out the [Landing Page](https://your-landing-page-url-here.com) for more details and screenshots of how this setup looks.*

This repository contains my personal configuration files for my Hyprland desktop environment setup, including configurations for Waybar, Rofi, Kitty, and the Greetd display manager.

## Prerequisites

Before setting up these configurations, ensure you have the following packages installed on your system:
- **`hyprland`**: The Wayland compositor itself.
- **`hyprlock`**: The screen locker for Hyprland.
- **`waybar`**: A highly customizable Wayland bar for Wlroots based compositors.
- **`rofi-wayland`**: A window switcher, application launcher, and dmenu replacement (Wayland fork).
- **`kitty`**: A fast, feature-rich, GPU-based terminal emulator.
- **`greetd`** (optional): A minimal and flexible login manager daemon.

## Installation & Setup

Clone this repository to your local machine:

```bash
git clone <repository-url>
cd Config
```

### 1. Hyprland & Hyprlock
The `hypr` directory contains the configurations for the Hyprland compositor (`hyprland.conf`) and the Hyprlock screen locker (`hyprlock.conf`).
These files should be placed inside your user's `.config/hypr/` directory.

```bash
mkdir -p ~/.config/hypr
cp -r hypr/* ~/.config/hypr/
```

### 2. Waybar
The `waybar` directory contains the configuration (`config.jsonc`), custom aesthetic styling (`style.css`), color themes, and a launch script.
These files should be placed inside your user's `.config/waybar/` directory.

```bash
mkdir -p ~/.config/waybar
cp -r waybar/* ~/.config/waybar/

# Make the launch script executable
chmod +x ~/.config/waybar/launch.sh
```

### 3. Rofi
The `rofi` directory contains the application launcher configuration (`config.rasi`) and associated theme resources (launchers, colors).
These files should be placed inside your user's `.config/rofi/` directory.

```bash
mkdir -p ~/.config/rofi
cp -r rofi/* ~/.config/rofi/
```

### 4. Kitty Terminal
The `kitty` directory contains the configuration for the Kitty terminal emulator.
This should be placed inside your user's `.config/kitty/` directory.

```bash
mkdir -p ~/.config/kitty
cp -r kitty/* ~/.config/kitty/
```

### 5. Display Manager (Greetd / Hyprlogin)
The `hyprlogin` directory contains configurations for setting up a graphical login screen using `greetd` and a Hyprland greeter session.
Setting this up requires root privileges as these are system-wide configurations.

1. **Configure greetd:** Replace the default `greetd` configuration with the provided `greetd-config.toml`.
   ```bash
   sudo cp hyprlogin/greetd-config.toml /etc/greetd/config.toml
   ```
2. **Setup Hyprland Greeter config:** The `greetd` config expects a specific Hyprland configuration for the login screen at `/usr/share/hyprlogin/`.
   ```bash
   sudo mkdir -p /usr/share/hyprlogin/
   sudo cp hyprlogin/hyprland-greeter.conf /usr/share/hyprlogin/
   ```
3. **Enable greetd service:** If not already enabled, enable it to start on boot.
   ```bash
   sudo systemctl enable greetd.service
   ```

## Structure Overview

- **`hypr/`**: Contains core compositor rules, monitor setup, and lock screen theming.
- **`waybar/`**: Contains an aesthetically optimized status bar layout, syncing JSONC configurations with CSS styling.
- **`rofi/`**: Contains modern application launcher interfaces.
- **`kitty/`**: Contains terminal UI and font configurations.
- **`hyprlogin/`**: Contains system-level configuration files for the display manager (`greetd`).
