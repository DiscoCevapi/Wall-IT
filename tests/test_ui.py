"""GTK tests use temporary state and mocked setters; no wallpapers are changed."""
import importlib.util
from pathlib import Path
import sys
import time
import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import wall_it_ui as ui


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    context = GLib.MainContext.default()
    while not predicate() and time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        time.sleep(0.01)
    assert predicate()


@pytest.fixture(scope="module")
def gui():
    if Gdk.Display.get_default() is None:
        pytest.skip("GTK workflow tests require a display")
    spec = importlib.util.spec_from_file_location("wall_it_test_gui", ROOT / "wallpaper-gui.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    ui.install(module)
    return module


@pytest.fixture
def window(gui, tmp_path, monkeypatch):
    wallpapers, cache = tmp_path / "wallpapers", tmp_path / "cache"
    wallpapers.mkdir()
    cache.mkdir()
    for name, color in (("zebra.png", "blue"), ("apple.png", "red"), ("blue sky.png", "green")):
        Image.new("RGB", (320, 180), color).save(wallpapers / name)
    config = SimpleNamespace(
        wallpaper_dir=wallpapers, cache_dir=cache,
        image_extensions={".png"}, monitor_wallpapers_file=cache / "monitor_wallpapers.json",
        matugen_schemes={"scheme-tonal-spot": "Tonal Spot"},
    )
    setter = Mock()
    for name, value in {
        "get_wallpaper_scaling": "crop", "get_current_effect": "none",
        "get_transition_effect": "fade", "get_theme": "system",
        "is_system_tray_enabled": False, "is_auto_change_enabled": False,
        "is_matugen_enabled": True, "get_matugen_scheme": "scheme-tonal-spot",
        "get_auto_change_interval": 300, "get_keybind_mode": "active",
    }.items():
        getattr(setter, name).return_value = value
    setter.set_wallpaper.return_value = True
    backend = Mock()
    backend.get_monitors.return_value = [
        {"connector": "DP-1", "resolution": "3440x1440", "width": 3440, "height": 1440},
        {"connector": "DP-2", "resolution": "1920x1080", "width": 1920, "height": 1080},
    ]
    monkeypatch.setattr(gui, "WallpaperConfig", lambda: config)
    monkeypatch.setattr(gui, "WallpaperSetter", lambda config: setter)
    monkeypatch.setattr(gui, "_import_backend_manager", lambda: backend)
    monkeypatch.setattr(gui.CompositorDetector, "detect_compositor", lambda: "labwc")
    app = Gtk.Application(application_id="com.wallit.UITest" + uuid.uuid4().hex,
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register(None)
    win = gui.WallpaperApp(app)
    wait_for(lambda: len(win.grid_view.wallpapers) == 3 and len(win._monitors) == 2)
    yield win
    win.quit_application()
    win.destroy()


def card_names(window):
    result = []
    child = window.grid_view.flowbox.get_first_child()
    while child:
        result.append(child.get_child().image_path.name)
        child = child.get_next_sibling()
    return result


def test_gallery_is_sorted_and_searchable(window):
    assert card_names(window) == ["apple.png", "blue sky.png", "zebra.png"]
    window.search.set_text("BLUE")
    window.grid_view.apply_filters()
    assert card_names(window) == ["blue sky.png"]
    window.search.set_text("")
    window.sort_dropdown.set_selected(1)
    window.grid_view.apply_filters()
    assert card_names(window) == ["zebra.png", "blue sky.png", "apple.png"]


def test_preview_does_not_apply_or_save_settings(window):
    window.grid_view.flowbox.select_child(window.grid_view.flowbox.get_child_at_index(0))
    window.scaling_dropdown.set_selected(2)
    wait_for(lambda: window._preview_ready)
    window.wallpaper_setter.set_wallpaper.assert_not_called()
    window.wallpaper_setter.set_wallpaper_scaling.assert_not_called()
    assert window.preview_picture.get_paintable() is not None


def test_apply_targets_secondary_once_without_second_theme_refresh(window):
    window._target_buttons["DP-2"].set_active(True)
    child = window.grid_view.flowbox.get_child_at_index(0)
    window.grid_view.flowbox.select_child(child)
    wait_for(lambda: window._preview_ready)
    window.apply_selected(None)
    window.apply_selected(None)  # Concurrent clicks must not enqueue duplicate work.
    wait_for(lambda: not window._applying)
    window.wallpaper_setter.set_wallpaper.assert_called_once_with(
        child.get_child().image_path, "DP-2", "fade", "none")
    window.wallpaper_setter.update_matugen_colors.assert_not_called()


def test_narrow_window_uses_preview_page_and_returns_to_sidebar(window, monkeypatch):
    monkeypatch.setattr(window, "get_width", lambda: 600)
    window.adapt_layout(window, None)
    assert window.inspector.get_parent() == window.preview_page
    assert window.preview_button.get_visible()
    monkeypatch.setattr(window, "get_width", lambda: 1160)
    window.adapt_layout(window, None)
    assert window.inspector.get_parent() == window.content
    assert not window.preview_button.get_visible()


def test_explicit_all_displays_is_preserved_when_outputs_refresh(window):
    window._target_buttons[None].set_active(True)
    assert window._target is None
    window._last_monitor_signature = None
    window.refresh_monitors()
    wait_for(lambda: window._last_monitor_signature is not None)
    assert window._target is None


def test_disconnected_target_never_silently_applies_to_main_display(window):
    window._target_buttons["DP-2"].set_active(True)
    window.backend_manager.get_monitors.return_value = [
        {"connector": "DP-1", "resolution": "3440x1440"}]
    window._last_monitor_signature = None
    window.refresh_monitors()
    wait_for(lambda: window._last_monitor_signature is not None)
    assert window._target == "DP-2"
    assert not window.valid_target()
    window.grid_view.flowbox.select_child(window.grid_view.flowbox.get_child_at_index(0))
    wait_for(lambda: window._preview_ready)
    assert not window.apply_button.get_sensitive()
    window.apply_selected(None)
    window.wallpaper_setter.set_wallpaper.assert_not_called()


def test_automation_uses_saved_settings_not_unsaved_preview_options(window):
    path = window.grid_view.wallpapers[0]
    window.scaling_dropdown.set_selected(2)  # Unsaved Fit-Blur preview.
    window.set_wallpaper_with_effect(path, "none")
    wait_for(lambda: not window._applying)
    window.wallpaper_setter.set_wallpaper_scaling.assert_called_once_with("crop")


def test_apply_failure_reenables_controls_without_reporting_success(window):
    window.wallpaper_setter.set_wallpaper.side_effect = RuntimeError("backend unavailable")
    window.grid_view.flowbox.select_child(window.grid_view.flowbox.get_child_at_index(0))
    wait_for(lambda: window._preview_ready)
    window.apply_selected(None)
    wait_for(lambda: not window._applying)
    assert window.apply_button.get_sensitive()
    assert "backend unavailable" in window.status_label.get_text()


def test_preferences_build_without_saving_values(window, monkeypatch):
    monkeypatch.setattr(Gtk.Window, "present", lambda *_: None)
    window.show_preferences()
    assert window.scheme_dropdown.get_sensitive()
    window.wallpaper_setter.set_matugen_enabled.assert_not_called()
    window.wallpaper_setter.set_auto_change_enabled.assert_not_called()
    for toplevel in list(Gtk.Window.get_toplevels()):
        if toplevel.get_title() == "Wall-It Preferences":
            toplevel.destroy()


def test_import_keeps_existing_files_and_adds_new_images(window, tmp_path):
    source = tmp_path / "imports"
    source.mkdir()
    Image.new("RGB", (20, 20), "orange").save(source / "apple.png")
    Image.new("RGB", (20, 20), "orange").save(source / "new.png")
    existing = (window.config.wallpaper_dir / "apple.png").read_bytes()
    window.import_paths([source])
    wait_for(lambda: len(window.grid_view.wallpapers) == 4)
    assert (window.config.wallpaper_dir / "apple.png").read_bytes() == existing
    assert (window.config.wallpaper_dir / "new.png").is_file()


def test_weather_controls_are_visible_on_main_and_narrow_preview_pages(window, monkeypatch):
    assert window.weather_controls.get_parent() == window.get_child()
    assert window.weather_suggest_button.get_visible()
    assert window.weather_overlay_button.get_label() == "Start animation"
    monkeypatch.setattr(window, "get_width", lambda: 600)
    window.adapt_layout(window, None)
    window.pages.set_visible_child_name("preview")
    assert window.weather_controls.get_visible()


def test_weather_animation_start_and_stop_are_explicit(window):
    overlay = window.weather_animation
    overlay.start_animation = Mock()
    overlay.stop_animation = Mock()
    overlay.overlay_process = SimpleNamespace(poll=lambda: None)
    window.toggle_weather_overlay(None)
    window.toggle_weather_overlay(None)
    wait_for(lambda: not window._weather_busy)
    overlay.start_animation.assert_called_once()
    assert window.weather_overlay_button.get_label() == "Stop animation"
    overlay.current_animation_type = "rain"
    window.toggle_weather_overlay(None)
    wait_for(lambda: not window._weather_busy)
    overlay.stop_animation.assert_called_once()
    assert window.weather_overlay_button.get_label() == "Start animation"
    window.wallpaper_setter.set_wallpaper.assert_not_called()


def test_weather_animation_failure_restores_start_control(window):
    overlay = window.weather_animation
    overlay.start_animation = Mock()
    overlay.overlay_process = None
    window.toggle_weather_overlay(None)
    wait_for(lambda: not window._weather_busy)
    assert window.weather_overlay_button.get_sensitive()
    assert window.weather_overlay_button.get_label() == "Start animation"
    assert "could not start" in window.status_label.get_text()
