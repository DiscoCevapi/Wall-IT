#!/usr/bin/env python3
"""
Wall-IT Wayfire Backend v1.0.0
Provides Wayfire-specific functionality for wallpaper management.

Wayfire is a wlroots-based Wayland compositor, so it shares the same
wallpaper daemon (awww) and layer-shell protocol as Labwc. This backend
extends LabwcBackend with Wayfire-specific process/environment detection.

Weather animations (GPU layer-shell overlay) work on Wayfire because
wlr-layer-shell is supported — the BOTTOM layer places the overlay above
the wallpaper but below application windows, identical to labwc behaviour.
"""

import os
import subprocess
import sys
import importlib.util
from pathlib import Path
from typing import Dict, List, Optional


# Import LabwcBackend to reuse all the awww + matugen + shell integration code
try:
    from wall_it_labwc_backend import LabwcBackend
except ImportError:
    labwc_path = Path(__file__).parent / "wall-it-labwc-backend.py"
    spec = importlib.util.spec_from_file_location("wall_it_labwc_backend", labwc_path)
    labwc_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(labwc_module)
    LabwcBackend = labwc_module.LabwcBackend


class WayfireBackend(LabwcBackend):
    """Backend for Wayfire Wayland compositor.

    Inherits all wallpaper, matugen and shell-integration logic from
    LabwcBackend — only detection and naming are Wayfire-specific.
    """

    def __init__(self):
        self.name = "Wayfire"
        self.verify_tools()
        self.awww_available = self._check_awww_daemon()

    def is_available(self) -> bool:
        """Return True when running inside a Wayfire session."""
        current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
        wayland_display = os.environ.get("WAYLAND_DISPLAY", "")

        if "wayfire" in current_desktop:
            return True
        # Fallback: check for the wayfire process (handles sessions that do
        # not export XDG_CURRENT_DESKTOP before wall-it starts).
        if wayland_display and self._check_wayfire_process():
            return True
        return False

    def _check_wayfire_process(self) -> bool:
        """Return True if a wayfire process is running."""
        try:
            result = subprocess.run(["pgrep", "-x", "wayfire"],
                                    capture_output=True, text=True)
            return result.returncode == 0
        except Exception:
            return False

    def get_active_monitor(self) -> Optional[str]:
        """Get the active monitor.

        Wayfire does not expose a focused-output query like hyprland/niri, so
        we fall back to the first monitor reported by wlr-randr (same
        behaviour as the labwc backend).
        """
        monitors = self.get_monitors()
        return monitors[0]["name"] if monitors else None

    def suggest_wayfire_keybind_setup(self):
        """Print wayfire keybind suggestions for wall-it."""
        print("\n🔧 Wayfire Keybind Setup Suggestions:")
        print("Add these lines to your Wayfire config (~/.config/wayfire.ini):")
        print("\n[core]")
        print("# Wall-IT keybinds")
        print("[command]")
        print("binding_wall_next = <super> <alt> KEY_N")
        print("command_wall_next = wall-it-next")
        print("binding_wall_prev = <super> <alt> KEY_P")
        print("command_wall_prev = wall-it-prev")
        print("binding_wall_gui  = <super> <alt> KEY_G")
        print("command_wall_gui  = python /usr/lib/wall-it/wallpaper-gui.py")


def test_wayfire_backend():
    """Quick smoke-test for the Wayfire backend."""
    backend = WayfireBackend()

    print("=" * 50)
    print("🚀 Wall-IT Wayfire Backend v1.0.0 Test")
    print("=" * 50)

    print(f"Wayfire Backend Available : {backend.is_available()}")
    print(f"awww Daemon Available     : {backend.awww_available}")
    print(f"matugen Available         : {backend._check_matugen_available()}")
    print(f"matugen Enabled           : {backend._is_matugen_enabled()}")
    print(f"Supports Per-Monitor      : {backend.supports_per_monitor_wallpapers()}")
    print(f"Supports Transitions      : {backend.supports_transitions()}")

    monitors = backend.get_monitors()
    print(f"\n🖥️  Monitors ({len(monitors)}):")
    for m in monitors:
        primary = " (Primary)" if m.get("primary") else ""
        print(f"  {m['name']}: {m.get('resolution', 'Unknown')}{primary}")

    active = backend.get_active_monitor()
    print(f"\n📍 Active Monitor: {active}")

    backend.suggest_wayfire_keybind_setup()
    print("\n✅ Wayfire Backend v1.0.0 Test Complete")


if __name__ == "__main__":
    test_wayfire_backend()
