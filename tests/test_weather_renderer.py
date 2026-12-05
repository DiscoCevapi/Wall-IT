"""Renderer lifecycle tests; these do not open windows or change wallpapers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image


@pytest.fixture
def overlay():
    pytest.importorskip("moderngl")
    gi = pytest.importorskip("gi")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
    except ValueError:
        pytest.skip("Weather overlay requires gtk4-layer-shell")
    path = Path(__file__).resolve().parents[1] / "wall-it-weather-overlay.py"
    spec = importlib.util.spec_from_file_location("weather_renderer_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def view_for(module, area):
    view = module.GLView.__new__(module.GLView)
    view.app = SimpleNamespace(fail=Mock())
    view.area = area
    view.ctx = None
    view.programs = {}
    view.vaos = {}
    view._upload_texture = Mock()
    return view


def test_each_output_attaches_to_its_current_gtk_context(overlay, monkeypatch):
    events = []
    current = {}
    contexts = [Mock(version_code=460), Mock(version_code=460)]

    def initialize():
        events.append(("init", current["output"]))

    def get_context():
        events.append(("get", current["output"]))
        return contexts[current["output"]]

    monkeypatch.setattr(overlay.moderngl, "init_context", initialize)
    monkeypatch.setattr(overlay.moderngl, "get_context", get_context)
    default_detection = Mock(side_effect=AssertionError("GLX detection must not run"))
    monkeypatch.setattr(overlay.moderngl, "create_context", default_detection)
    views = []
    for output in range(2):
        area = Mock()
        area.get_error.return_value = None

        def make_current(output=output):
            current["output"] = output
            events.append(("current", output))

        area.make_current.side_effect = make_current
        view = view_for(overlay, area)
        view.on_realize(area)
        assert view.ctx is contexts[output]
        assert set(view.programs) == set(overlay.FRAGMENTS)
        view._upload_texture.assert_called_once()
        view.app.fail.assert_not_called()
        views.append(view)
    assert views[0].ctx is not views[1].ctx
    assert events == [
        ("current", 0), ("init", 0), ("get", 0),
        ("current", 1), ("init", 1), ("get", 1),
    ]
    default_detection.assert_not_called()


def test_gtk_context_error_stops_overlay(overlay):
    area = Mock()
    area.get_error.return_value = RuntimeError("EGL unavailable")
    view = view_for(overlay, area)
    view.on_realize(area)
    view.app.fail.assert_called_once()
    view._upload_texture.assert_not_called()


def test_context_attachment_failure_stops_overlay(overlay, monkeypatch):
    area = Mock()
    area.get_error.return_value = None
    monkeypatch.setattr(overlay.moderngl, "init_context",
                        Mock(side_effect=RuntimeError("No EGL context")))
    view = view_for(overlay, area)
    view.on_realize(area)
    view.app.fail.assert_called_once()
    view._upload_texture.assert_not_called()


def test_opengl_33_is_required(overlay, monkeypatch):
    area = Mock()
    area.get_error.return_value = None
    monkeypatch.setattr(overlay.moderngl, "init_context", Mock())
    monkeypatch.setattr(overlay.moderngl, "get_context", Mock(return_value=Mock(version_code=320)))
    view = view_for(overlay, area)
    view.on_realize(area)
    view.app.fail.assert_called_once()
    view._upload_texture.assert_not_called()


def test_unrealize_makes_the_owning_context_current(overlay):
    area = Mock()
    view = view_for(overlay, area)
    resource = Mock()
    resource.release.side_effect = lambda: area.make_current.assert_called_once()
    view.vaos["snow"] = resource
    view.texture = None
    view.on_unrealize(area)
    area.make_current.assert_called_once()
    resource.release.assert_called_once()
    assert view.ctx is None


def test_gpu_failure_returns_unsuccessful_exit_status(overlay):
    controller = overlay.WeatherOverlay.__new__(overlay.WeatherOverlay)
    controller._stopping = False
    controller._failed = False
    controller.windows = []
    controller.app = Mock()
    controller.app.run.return_value = 0
    controller.fail()
    assert controller.run() == 1
    controller.app.quit.assert_called_once()


def image_view(module, connector):
    view = module.GLView.__new__(module.GLView)
    view.connector = connector
    view.wallpaper = None
    view.wallpaper_path = None
    view.wallpaper_gen = 0
    view._wp_sig = None
    view.texture = None
    view.tex_gen = -1
    view.ctx = Mock()
    return view


def test_query_parser_keeps_output_names_and_processed_paths_with_spaces(overlay, tmp_path):
    first = tmp_path / "effect_cyberpunk_main screen.png"
    second = tmp_path / "fit-blur.jpg"
    result = overlay.parse_wallpapers(
        f": DP-1: 2868x1200, scale: 1.2, currently displaying: image: {first}\n"
        f"DP-2: 1920x1080, scale: 1, currently displaying: image: {second}\n"
        "HDMI-A-1: 1920x1080, currently displaying: color: 000000\n")
    assert result == {"DP-1": first, "DP-2": second}


def test_query_falls_back_to_swww_and_bounds_subprocess_time(overlay, monkeypatch, tmp_path):
    run = Mock(side_effect=[
        FileNotFoundError("awww unavailable"),
        SimpleNamespace(stdout=f"DP-2: image: {tmp_path / 'processed.png'}"),
    ])
    monkeypatch.setattr(overlay.subprocess, "run", run)
    assert overlay.query_wallpapers() == {"DP-2": tmp_path / "processed.png"}
    assert [call.args[0] for call in run.call_args_list] == [["awww", "query"], ["swww", "query"]]
    assert all(call.kwargs["timeout"] == 1 for call in run.call_args_list)


def test_query_does_not_replace_a_responsive_blank_daemon(overlay, monkeypatch):
    run = Mock(return_value=SimpleNamespace(stdout="DP-1: currently displaying: color: 000000"))
    monkeypatch.setattr(overlay.subprocess, "run", run)
    assert overlay.query_wallpapers() == {}
    run.assert_called_once()


def test_query_failures_are_distinct_from_known_blank_outputs(overlay, monkeypatch):
    run = Mock(side_effect=overlay.subprocess.TimeoutExpired("query", 1))
    monkeypatch.setattr(overlay.subprocess, "run", run)
    assert overlay.query_wallpapers() is None
    assert run.call_count == 2


def test_each_view_uploads_its_own_processed_pixels(overlay, tmp_path):
    paths = {}
    for connector, color in (("DP-1", "red"), ("DP-2", "blue")):
        paths[connector] = tmp_path / f"effect_cyberpunk_{connector}.png"
        Image.new("RGB", (8, 4), color).save(paths[connector])
    views = [image_view(overlay, connector) for connector in paths]
    for view in views:
        view.app = SimpleNamespace(wallpaper=(1, 1, b"wrong"))
        view.update_wallpaper(paths[view.connector])
        view._upload_texture()
        with Image.open(paths[view.connector]) as image:
            expected = image.convert("RGBA").tobytes()
        view.ctx.texture.assert_called_once_with((8, 4), 4, expected)
    assert views[0].wallpaper[2] != views[1].wallpaper[2]


def test_refresh_changes_only_the_affected_output(overlay, tmp_path, monkeypatch):
    paths = {}
    for connector, color in (("DP-1", "red"), ("DP-2", "blue")):
        paths[connector] = tmp_path / f"{connector}.png"
        Image.new("RGB", (8, 4), color).save(paths[connector])
    views = [image_view(overlay, connector) for connector in paths]
    for view in views:
        view.update_wallpaper(paths[view.connector])
    before = [(view.wallpaper, view.wallpaper_gen) for view in views]
    replacement = tmp_path / "processed DP-2 new.png"
    Image.new("RGB", (8, 4), "green").save(replacement)
    paths["DP-2"] = replacement
    monkeypatch.setattr(overlay, "query_wallpapers", lambda: paths)
    controller = overlay.WeatherOverlay.__new__(overlay.WeatherOverlay)
    controller.views = views
    controller._check_wallpaper()
    assert (views[0].wallpaper, views[0].wallpaper_gen) == before[0]
    assert views[1].wallpaper != before[1][0]
    assert views[1].wallpaper_gen == before[1][1] + 1


def test_missing_output_never_borrows_the_other_output_image(overlay, tmp_path, monkeypatch):
    path = tmp_path / "DP-1.png"
    Image.new("RGB", (8, 4), "red").save(path)
    views = [image_view(overlay, connector) for connector in ("DP-1", "DP-2")]
    monkeypatch.setattr(overlay, "query_wallpapers", lambda: {"DP-1": path})
    controller = overlay.WeatherOverlay.__new__(overlay.WeatherOverlay)
    controller.views = views
    controller._check_wallpaper()
    assert views[0].wallpaper is not None
    assert views[1].wallpaper is None
    views[1]._upload_texture()
    views[1].ctx.texture.assert_not_called()


def test_temporarily_deleted_same_source_retains_only_its_own_cached_image(overlay, tmp_path):
    path = tmp_path / "effect.png"
    Image.new("RGB", (8, 4), "red").save(path)
    view = image_view(overlay, "DP-1")
    view.update_wallpaper(path)
    before = (view.wallpaper, view.wallpaper_gen)
    path.unlink()
    view.update_wallpaper(path)
    assert (view.wallpaper, view.wallpaper_gen) == before
    view.update_wallpaper(tmp_path / "different.png")
    assert view.wallpaper is None


def test_corrupt_source_is_retried_and_does_not_fall_back_to_another_image(overlay, tmp_path):
    path = tmp_path / "corrupt.png"
    path.write_bytes(b"invalid PNG")
    view = image_view(overlay, "DP-2")
    view.update_wallpaper(path)
    assert view.wallpaper is None
    Image.new("RGB", (8, 4), "blue").save(path)
    view.update_wallpaper(path)
    assert view.wallpaper is not None


def test_atomic_source_replacement_invalidates_only_that_texture(overlay, tmp_path):
    path = tmp_path / "effect.png"
    Image.new("RGB", (8, 4), "red").save(path)
    view = image_view(overlay, "DP-2")
    view.update_wallpaper(path)
    generation = view.wallpaper_gen
    replacement = tmp_path / "replacement.png"
    Image.new("RGB", (8, 4), "blue").save(replacement)
    replacement.replace(path)
    view.update_wallpaper(path)
    assert view.wallpaper_gen == generation + 1
    assert view.wallpaper[2][:4] == bytes((0, 0, 255, 255))


@pytest.mark.parametrize("response, retained", [(None, True), ({}, False)])
def test_query_failure_preserves_cache_but_known_blank_clears_it(
        overlay, tmp_path, monkeypatch, response, retained):
    path = tmp_path / "effect.png"
    Image.new("RGB", (8, 4), "red").save(path)
    view = image_view(overlay, "DP-1")
    view.update_wallpaper(path)
    monkeypatch.setattr(overlay, "query_wallpapers", lambda: response)
    controller = overlay.WeatherOverlay.__new__(overlay.WeatherOverlay)
    controller.views = [view]
    controller._check_wallpaper()
    assert (view.wallpaper is not None) == retained


@pytest.mark.parametrize("effect", ["rain", "storm", "sun", "snow"])
def test_missing_texture_skips_opaque_effects_but_keeps_transparent_particles(overlay, effect):
    view = image_view(overlay, "DP-2")
    view.tex_gen = view.wallpaper_gen
    view.app = SimpleNamespace(effects=[(effect, {})], elapsed=lambda: 1)
    view.programs = {effect: Mock()}
    view.vaos = {effect: Mock()}
    area = Mock()
    area.get_scale_factor.return_value = 1
    area.get_width.return_value = 1920
    area.get_height.return_value = 1080
    view.on_render(area, None)
    view.ctx.clear.assert_called_once_with(0.0, 0.0, 0.0, 0.0)
    assert view.vaos[effect].render.call_count == (0 if effect in overlay.NEEDS_WALLPAPER else 1)


def test_texture_size_is_bounded_and_source_is_not_modified(overlay, tmp_path, monkeypatch):
    path = tmp_path / "large.png"
    Image.new("RGB", (80, 40), "red").save(path)
    original = path.read_bytes()
    monkeypatch.setattr(overlay, "MAX_TEXTURE_SIDE", 16)
    assert overlay.load_wallpaper_rgba(path)[:2] == (16, 8)
    assert path.read_bytes() == original
