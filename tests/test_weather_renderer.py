"""Renderer lifecycle tests; these do not open windows or change wallpapers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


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
