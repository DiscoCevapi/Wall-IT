# Wall-IT - Professional Wallpaper Manager

**Version 2.1.0** - Refactored Edition

A professional, modular wallpaper manager for Linux with support for multiple desktop environments, per-monitor wallpaper management, photo effects, and Material You color theming via matugen.

## Gallery-first interface

The GTK4 interface now separates browsing from desktop changes:

- Choose a display card, or explicitly choose **All displays**.
- Search filenames and sort the collection by name or newest first.
- Select an image to preview its fit and photo effect at the target display's aspect ratio.
- Choose **Apply to …** to change the desktop. Double-click remains a quick-apply shortcut.
- On narrow windows, use the preview button to open a dedicated preview page and **Collection** to return.
- **Fit with blurred background** exposes the existing Fit-Blur mode.
- Weather suggestions and a clear **Start/Stop animation** control are available directly in the main window, including the narrow preview page.
- Preferences contain dynamic colors, automation, shortcut targeting, tray/system settings and folder imports.
- Removal moves an image into `.removed` rather than permanently deleting it. The confirmation defaults to Cancel.

Preview generation does not apply wallpapers, save effect/fit choices, or invoke Matugen. Effects are rendered on a downsampled preview; full-resolution results can differ slightly. Apply operations are serialized and delegate theme synchronization to the existing setter once. A disconnected target cannot silently fall back to another display.

`wall_it_ui.py` contains the interface; `wall_it_library.py` contains deterministic collection ordering, bounded background workers, thumbnail caching and preview rendering. Desktop integrations can call `wall_it_ui.install(gui)` after configuring their backend adapters. The interface requires GTK 4.12 or newer.

Run the regression suite with `pytest -q tests`. GTK workflow tests use temporary state and mocked wallpaper setters, and skip when no display is available.

### Weather renderer verification

The optional GPU weather overlay requires ModernGL 5.10 or newer and gtk4-layer-shell. Each display attaches a fresh ModernGL wrapper to its GTK-owned current context; on Wayland this uses EGL, not GLX or a separate headless context. GTK remains responsible for context ownership and presentation. Initialization failures return a nonzero exit status.

Each view loads its own connector's processed image from `awww query` or `swww query`, rather than sharing `~/.current-wallpaper` or guessing an image from the collection. Image changes refresh only the affected output. Failed queries preserve that output's cache; a temporarily deleted, unchanged source can retain its own decoded pixels. A new missing/corrupt source or known blank output clears its texture. Wallpaper-dependent effects then remain transparent instead of painting a different monitor's image or a grey fallback. Transparent particle effects can still run.

Run `python3 tests/verify_weather_renderer.py --expect-monitors 2` from a live Wayland session to briefly render real snow on both outputs. Add `--effect rain --expect-distinct-wallpapers` or `--effect sun --expect-distinct-wallpapers` to test wallpaper-dependent effects with two different wallpapers. The test checks connector-specific GPU texture bytes against each processed source, distinct context wrappers, all six shader compilations, changing nontransparent framebuffer pixels, desktop-layer placement, clean private-IPC shutdown and unchanged wallpaper selections. Stop any existing weather overlay first.

Add `--effect rain --missing-output DP-2` to simulate an unknown source without changing either daemon wallpaper; that output must render a transparent framebuffer. `--renderer /usr/lib/wall-it/wall-it-weather-overlay.py` verifies an installed renderer rather than the checkout.

If application windows cover the desktop, add `--show-above-windows` to temporarily expose the test surfaces above applications, avoiding compositor occlusion throttling. They return to the desktop layer before shutdown. The test does not contact the weather service; live weather selection is separate from this renderer check.

### Redesign verification

The 2026-12-04 validation passed all 26 application tests. Coverage includes deterministic search/sort order, size-aware thumbnail caching, bounded workers, cancellation of obsolete results, non-destructive previews, Fit-Blur, explicit secondary-display targeting, disconnected-display safeguards, serialized apply operations, backend-failure recovery, preferences and imports that preserve existing files.

The GUI makes one call to the configured wallpaper setter per apply and does not request a second Matugen refresh. Existing desktop adapters remain responsible for their wallpaper/theme pipeline. Wide and narrow GTK layouts were also rendered and checked without applying real wallpapers.

The managed Labwc deployment loads the UI from user-owned files after installing its backend adapter; no package-owned files are overwritten. An existing GUI process must be fully quit and reopened to load upgraded Python code. A successful isolated startup test is not proof of a physical monitor hotplug or display-manager login.

## ✨ Features

- 🖼️ **Multi-Monitor Support** - Independent wallpaper management per monitor
- 🎨 **Photo Effects** - Blur, sharpen, grayscale, dramatic, vintage, and sepia effects
- 🌈 **Material You Integration** - Automatic color theme generation with matugen
- ⚡ **Fast Transitions** - Smooth wallpaper transitions with configurable effects
- 🖥️ **Multi-Backend Support** - Works with Niri, KDE, Hyprland, LabWC, and X11/Openbox
- ⌨️ **Keybind Support** - Switch wallpapers with keyboard shortcuts
- 🔄 **Configurable** - Environment variables for custom paths and settings
- 🎯 **Fit-Blur Mode** - Perfect for ultrawide monitors! Fits image and fills sides with blurred background

## 🚀 Performance Improvements (v2.1.0)

This refactored version includes significant performance and code quality improvements:

- **Faster Transitions**: Reduced transition duration from 1.5s to 0.8s (47% faster)
- **Smoother Animation**: Increased FPS from 30 to 60 for silky-smooth transitions
- **Matugen Timeout**: Added 5-second timeout to prevent blocking on large images
- **Code Deduplication**: Extracted 95% duplicate code into shared modules
- **Type Safety**: Added comprehensive type hints throughout
- **Atomic Operations**: Improved symlink updates with atomic file operations
- **Better Error Handling**: More specific error messages and FileNotFoundError handling
- **Robust Parsing**: Regex-based monitor parsing (more reliable than string splitting)
- **Configurable Constants**: Centralized configuration module for easy customization

## 📦 Installation

### Prerequisites

```bash
# Core dependencies
 sudo pacman -S python python-pillow python-numpy gtk4 python-gobject

# Backend dependencies (install what you need)
 sudo pacman -S swww  # For Niri/swww backend
 sudo pacman -S feh   # For X11/Openbox backend (recommended)
# sudo pacman -S xwallpaper  # Alternative: enables per-monitor X11 support
# sudo pacman -S nitrogen    # Alternative: GUI-friendly X11 setter

# Optional
sudo pacman -S matugen  # For Material You color theming
```

### Install Wall-IT (local scripts)

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/wall-it.git
cd wall-it

# Install to ~/.local/bin
./install.sh

# Or manually:
cp wall-it-*.py ~/.local/bin/
cp wall_it_ui.py wall_it_library.py ~/.local/bin/
cp wall-it-next ~/.local/bin/
cp wall-it-prev ~/.local/bin/
cp start-wall-it ~/.local/bin/
cp wallpaper-gui.py ~/.local/bin/
chmod +x ~/.local/bin/wall-it-* ~/.local/bin/start-wall-it ~/.local/bin/wallpaper-gui.py
```

### Install as a desktop application (system-wide)

This repository now ships packaging assets for desktop integration:

- Desktop file: `wall-it.desktop` (`Exec=wall-it-gui`, `Icon=wall-it`)
- Icon asset: `assets/wall-it.svg`
- Stable launchers: `wall-it`, `wall-it-gui`, `wall-it-start`, `wall-it-next`, `wall-it-prev`
- AUR packaging files: `PKGBUILD`, `.SRCINFO`

### AUR package workflow (`wall-it-git`)

```bash
# Build locally
cd /path/to/Wall-IT
makepkg -si
```

`wall-it-git` now declares `python-cairo` as a hard dependency so `wall-it-gui` works on first launch in clean installs.

For publishing to AUR:

```bash
# Update srcinfo whenever PKGBUILD changes
makepkg --printsrcinfo > .SRCINFO

# Push PKGBUILD + .SRCINFO to your AUR repo (wall-it-git)
```

## 🎮 Usage

### Command Line

```bash
# Switch to next wallpaper
wall-it-next

# Switch to previous wallpaper
wall-it-prev

# Start Wall-IT at login (add to your startup scripts)
wall-it-start

# Launch GUI
wall-it-gui
```

### Keybindings

Add these to your compositor configuration:

#### Niri
```kdl
binds {
    Mod+W { spawn "wall-it-next"; }
    Mod+Shift+W { spawn "wall-it-prev"; }
}
```

#### Hyprland
```conf
bind = $mainMod, W, exec, wall-it-next
bind = $mainMod SHIFT, W, exec, wall-it-prev
```

#### Openbox
Add inside the `<keyboard>` section of `~/.config/openbox/rc.xml`:
```xml
<!-- Wall-IT Keybinds -->
<keybind key="W-A-n">
  <action name="Execute"><command>wall-it-next</command></action>
</keybind>
<keybind key="W-A-p">
  <action name="Execute"><command>wall-it-prev</command></action>
</keybind>
<keybind key="W-A-g">
  <action name="Execute"><command>wall-it-gui</command></action>
</keybind>
```
Then reload: `openbox --reconfigure`

## ⚙️ Configuration

Wall-IT uses a centralized configuration module that can be customized via environment variables:

### Environment Variables

```bash
# Custom wallpaper directory (default: ~/Pictures/Wallpapers)
export WALLIT_WALLPAPER_DIR="$HOME/Images/Wallpapers"

# Custom cache directory (default: ~/.cache/wall-it)
export WALLIT_CACHE_DIR="$HOME/.cache/my-wall-it"

# Custom current wallpaper symlink (default: ~/.current-wallpaper)
export WALLIT_CURRENT_WALLPAPER="$HOME/.current-wp"
```

### Configuration Files

Wall-IT stores its configuration in `~/.cache/wall-it/`:

- `transition_effect` - Current transition type (fade, wipe, grow, etc.)
- `current_effect` - Active photo effect (none, blur, vintage, etc.)
- `wallpaper_scaling` - Scaling mode (crop, fit, stretch, **fit-blur**)
- `keybind_mode` - Keybind behavior (all monitors or active only)
- `matugen_enabled` - Enable/disable Material You theming
- `matugen_scheme` - Color scheme (scheme-expressive, scheme-tonal-spot, etc.)
- `monitor_state.json` - Per-monitor wallpaper tracking

### Fit-Blur Mode for Ultrawide Monitors

Perfect for 21:9 or 32:9 ultrawides! The `fit-blur` scaling mode:
1. Fits the image to screen height (maintains aspect ratio)
2. Fills the sides with a zoomed, heavily blurred version of the image
3. Darkens the blurred background for better contrast
4. No black bars!

To enable:
```bash
echo "fit-blur" > ~/.cache/wall-it/wallpaper_scaling
```

Or use the GUI wallpaper manager to select "Fit-Blur" from the scaling options.

### Performance Tuning

Edit `wall-it-config.py` to adjust:

```python
# Transition speed (seconds)
TRANSITION_DURATION = 0.8  # Lower = faster (min 0.3)

# Transition smoothness (FPS)
TRANSITION_FPS = 60  # Higher = smoother (max 120)

# Matugen timeout (seconds)
# Adjust in wall-it-common.py, line 81
timeout=5.0  # Increase for very large images
```

## 🏗️ Architecture

### Module Structure

```
wall-it-config.py          # Centralized configuration and constants
wall-it-common.py          # Shared utility functions
wall-it-backend-manager.py # Multi-backend abstraction layer
wall-it-monitor-state.py   # Per-monitor state management
wall-it-next               # Next wallpaper script
wall-it-prev               # Previous wallpaper script
start-wall-it              # Startup/initialization script
wallpaper-gui.py           # GTK4 GUI application
```

### Backend Support

- **Niri** (via swww) - Full support with per-monitor and transitions
- **KDE Plasma** - Full support via plasma-apply-wallpaperimage
- **Hyprland** (via swww) - Full support with per-monitor and transitions
- **LabWC** - Basic support
- **X11/Openbox** - Full support via feh (all monitors) or xwallpaper (per-monitor); no transitions

## 🐛 Troubleshooting

### Wallpaper changes are slow

1. Check if matugen is blocking:
   ```bash
   # Disable matugen temporarily
   echo "false" > ~/.cache/wall-it/matugen_enabled
   ```

2. Adjust transition speed in `wall-it-config.py`:
   ```python
   TRANSITION_DURATION = 0.5  # Faster
   ```

### Transitions don't work

Ensure swww daemon is running:
```bash
pgrep swww-daemon || start-wall-it
```

### No wallpapers found

Check your wallpaper directory:
```bash
ls ~/Pictures/Wallpapers/
# Or check custom directory
echo $WALLIT_WALLPAPER_DIR
```

## 📝 Changelog

### Version 2.2.0 (2024-12-14) - Ultrawide Edition

#### New Features
- **Fit-Blur Scaling Mode** - Perfect for ultrawide monitors!
  - Fits standard 16:9/portrait images while preserving aspect ratio
  - Fills sides with beautifully blurred, darkened background
  - No more black bars on 21:9 or 32:9 displays
  - Automatic screen resolution detection (tested on 3440x1440)
  - Cached processing for instant wallpaper switching
  - Works with photo effects (effects applied first, then fit-blur)
  - Integrated in both CLI (keybinds) and GUI (double-click)

#### Technical
- New `wall-it-image-processor.py` module for advanced image processing
- Standalone CLI tool for testing: `wall-it-image-processor.py image.jpg -o output.jpg`
- Customizable blur radius (default: 40) and zoom factor (default: 1.5x)
- Smart caching based on file modification time

### Version 2.1.0 (2024-12-09) - Refactored Edition

#### Performance
- Reduced transition duration from 1.5s to 0.8s (47% faster)
- Increased transition FPS from 30 to 60 (100% smoother)
- Added 5-second timeout for matugen to prevent blocking

#### Code Quality
- Extracted duplicate code into `wall-it-common.py` module
- Created centralized `wall-it-config.py` for all constants
- Added comprehensive type hints throughout codebase
- Improved error handling with specific exception types
- Replaced string parsing with robust regex patterns

#### Reliability
- Atomic symlink updates to prevent race conditions
- Better FileNotFoundError handling for missing binaries
- Validated transition values to prevent 'none' transition bug
- Improved JSON state file handling with validation

#### Architecture
- Modular design with clear separation of concerns
- Configurable via environment variables
- DRY principle applied (wall-it-next and wall-it-prev share code)
- Documented transition safety checks

## 🤝 Contributing

Contributions are welcome! Please:

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly
5. Submit a pull request

## 📄 License

[Your chosen license here]

## 🙏 Credits

- Original concept and implementation
- Refactored by AI Assistant for improved performance and maintainability
- Community contributions welcome!

## 📧 Support

For issues, questions, or suggestions:
- Open an issue on GitHub
- Check existing issues first
- Provide system information and error messages
