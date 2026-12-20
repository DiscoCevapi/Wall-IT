"""Exercise the GL lifecycle without requiring GTK, a GPU, or layer-shell."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest


@pytest.fixture
def renderer():
    # Load only GLView so these tests also run without optional weather deps.
    path = Path(__file__).resolve().parents[1] / "wall-it-weather-overlay.py"
    tree = ast.parse(path.read_text())
    view_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "GLView"
    )
    gl = Mock()
    namespace = {"moderngl": gl, "FRAGMENTS": {}, "VERTEX_SHADER": ""}
    exec(compile(ast.Module(body=[view_class], type_ignores=[]), str(path), "exec"),
         namespace)
    return SimpleNamespace(view_class=namespace["GLView"], gl=gl)


def make_view(renderer):
    view = renderer.view_class.__new__(renderer.view_class)
    view.app = Mock()
    view.ctx = None
    view._upload_texture = Mock()
    view.programs = {}
    view.vaos = {}
    area = Mock()
    area.get_error.return_value = None
    return view, area


def test_each_monitor_wraps_its_own_current_context(renderer):
    first, first_area = make_view(renderer)
    second, second_area = make_view(renderer)
    contexts = [Mock(version_code=460), Mock(version_code=460)]
    renderer.gl.get_context.side_effect = contexts
    order = Mock()
    order.attach_mock(first_area.make_current, "first_current")
    order.attach_mock(second_area.make_current, "second_current")
    order.attach_mock(renderer.gl.init_context, "init")
    order.attach_mock(renderer.gl.get_context, "get")

    first.on_realize(first_area)
    second.on_realize(second_area)

    assert first.ctx is contexts[0]
    assert second.ctx is contexts[1]
    assert order.mock_calls == [
        call.first_current(), call.init(), call.get(),
        call.second_current(), call.init(), call.get(),
    ]
    renderer.gl.create_context.assert_not_called()
    for view in (first, second):
        view._upload_texture.assert_called_once_with()
        view.app.fail.assert_not_called()


def test_gtk_context_error_stops_overlay(renderer):
    view, area = make_view(renderer)
    area.get_error.return_value = RuntimeError("GTK context unavailable")

    view.on_realize(area)

    view.app.fail.assert_called_once_with()
    renderer.gl.init_context.assert_not_called()
    view._upload_texture.assert_not_called()


@pytest.mark.parametrize("failure", ["loader", "version"])
def test_context_initialization_failure_stops_overlay(renderer, failure):
    view, area = make_view(renderer)
    if failure == "loader":
        renderer.gl.init_context.side_effect = RuntimeError("EGL unavailable")
    else:
        renderer.gl.get_context.return_value = Mock(version_code=320)

    view.on_realize(area)

    assert view.ctx is None
    view.app.fail.assert_called_once_with()
    view._upload_texture.assert_not_called()
