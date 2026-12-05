#!/usr/bin/env python3
"""Opt-in live Wayland smoke test: briefly draws an effect, then removes it."""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=4,
                        help="Seconds to render the effect (minimum 2)")
    parser.add_argument("--effect", choices=("snow", "rain", "sun", "storm"), default="snow")
    parser.add_argument("--expect-distinct-wallpapers", action="store_true")
    parser.add_argument("--missing-output",
                        help="Test transparent fallback by hiding only this output from discovery")
    parser.add_argument("--renderer", type=Path,
                        default=Path(__file__).resolve().parents[1] / "wall-it-weather-overlay.py")
    parser.add_argument("--expect-monitors", type=int, default=2)
    parser.add_argument("--show-above-windows", action="store_true",
                        help="Briefly expose test surfaces above apps to avoid occlusion throttling")
    args = parser.parse_args()
    if args.duration < 2:
        parser.error("--duration must be at least 2 seconds")
    if args.missing_output and args.effect == "snow":
        parser.error("--missing-output requires a wallpaper-dependent effect")
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            argv = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
            if len(argv) > 1 and Path(argv[1]).name == "wall-it-weather-overlay.py":
                raise RuntimeError("Stop the existing weather overlay before this test")
        except (OSError, UnicodeError):
            continue
    before = subprocess.check_output(["awww", "query"], text=True, timeout=3)
    # Import before GTK so the renderer can preload gtk4-layer-shell correctly.
    spec = importlib.util.spec_from_file_location("weather_live_verification", args.renderer)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected_paths = module.parse_wallpapers(before)
    if args.missing_output:
        assert args.missing_output in expected_paths, "Requested missing-output test is not connected"
        query = module.query_wallpapers

        def filtered_query():
            images = query()
            if images is not None:
                images.pop(args.missing_output, None)
            return images

        module.query_wallpapers = filtered_query
    counts, samples, errors, results = {}, {}, [], []
    original = module.GLView.on_render

    def render(view, area, context):
        try:
            result = original(view, area, context)
            if view.ctx is not None:
                key = id(view)
                counts[key] = counts.get(key, 0) + 1
                assert module.Gdk.GLContext.get_current() == area.get_context()
                if counts[key] in (2, 30):
                    framebuffer = view.ctx.detect_framebuffer()
                    width, height = framebuffer.size
                    pixels = framebuffer.read(
                        viewport=(0, 0, min(512, width), min(512, height)), components=4)
                    samples.setdefault(key, []).append(hashlib.sha256(pixels).hexdigest())
                    if view.connector == args.missing_output:
                        assert not any(pixels), "Missing output painted over its real wallpaper"
                    else:
                        assert any(pixels[3::4]), "Framebuffer is fully transparent"
            return result
        except Exception as exc:
            errors.append(f"Render failure: {exc}")
            view.app.quit()
            return True

    module.GLView.on_render = render
    with tempfile.TemporaryDirectory(prefix="wall-it-weather-smoke-") as temporary:
        module.IPC_DIR = Path(temporary)
        module.STOP_FILE = module.IPC_DIR / "stop"
        overlay = module.WeatherOverlay(force=args.effect)
        make_window = overlay._make_window

        def make_test_window(monitor):
            make_window(monitor)
            if overlay._stopping:
                return
            win = overlay.windows[-1]
            assert module.Gtk4LayerShell.get_layer(win) == module.Gtk4LayerShell.Layer.BOTTOM
            if args.show_above_windows:
                module.Gtk4LayerShell.set_layer(win, module.Gtk4LayerShell.Layer.OVERLAY)

        overlay._make_window = make_test_window

        def inspect():
            try:
                monitors = module.Gdk.Display.get_default().get_monitors()
                assert len(overlay.views) == monitors.get_n_items() == args.expect_monitors
                assert len({id(view.ctx) for view in overlay.views}) == args.expect_monitors
                texture_hashes = set()
                for win, view in zip(overlay.windows, overlay.views):
                    assert module.Gtk4LayerShell.is_layer_window(win)
                    if args.show_above_windows:
                        module.Gtk4LayerShell.set_layer(win, module.Gtk4LayerShell.Layer.BOTTOM)
                    assert module.Gtk4LayerShell.get_layer(win) == module.Gtk4LayerShell.Layer.BOTTOM
                    assert view.area.get_error() is None, str(view.area.get_error())
                    assert set(view.programs) == set(module.FRAGMENTS), "Shader compilation incomplete"
                    frames = counts.get(id(view), 0)
                    assert frames >= 30, f"Only {frames} frames rendered"
                    monitor = module.Gtk4LayerShell.get_monitor(win)
                    connector = monitor.get_connector()
                    assert view.connector == connector
                    if connector == args.missing_output:
                        assert view.wallpaper is None and view.texture is None
                        source = "transparent missing-source fallback"
                    else:
                        assert len(set(samples.get(id(view), []))) == 2, "Frames did not animate"
                        expected_path = expected_paths[connector]
                        assert view.wallpaper_path == expected_path, "Wrong output's source selected"
                        expected = module.load_wallpaper_rgba(expected_path)
                        assert view.wallpaper == expected, "Processed image pixels were not preserved"
                        view.area.make_current()
                        assert view.texture.size == expected[:2]
                        pixels = view.texture.read(alignment=1)
                        assert pixels == expected[2], "GPU texture differs from this output's source"
                        texture_hashes.add(hashlib.sha256(pixels).hexdigest())
                        source = expected_path.name
                    results.append((connector, frames, len(view.programs), source))
                if args.expect_distinct_wallpapers:
                    expected_count = args.expect_monitors - bool(args.missing_output)
                    assert len(texture_hashes) == expected_count, "Outputs reused the same pixels"
                module.STOP_FILE.write_text("stop")
            except Exception as exc:
                errors.append(f"Verification failure: {exc}")
                overlay.quit()
            return module.GLib.SOURCE_REMOVE

        def watchdog():
            errors.append("Renderer did not exit after stop-file request")
            overlay.quit()
            return module.GLib.SOURCE_REMOVE

        inspection = module.GLib.timeout_add(int(args.duration * 1000), inspect)
        guard = module.GLib.timeout_add(int((args.duration + 3) * 1000), watchdog)
        try:
            status = overlay.run()
            assert status == 0, f"Renderer exited with status {status}"
            assert not errors, errors
            assert module.STOP_FILE.exists(), "Stop-file check did not complete"
        finally:
            overlay.quit()
            context = module.GLib.MainContext.default()
            for source_id in (inspection, guard):
                if context.find_source_by_id(source_id):
                    module.GLib.source_remove(source_id)
            after = subprocess.check_output(["awww", "query"], text=True, timeout=3)
            assert before == after, "Wallpaper state changed during the test"
    for name, frames, shaders, source in results:
        print(f"PASS {name}: {args.effect}, {frames} GPU frames; {shaders} shaders; source={source}")
    print("PASS per-output GPU textures, distinct GTK contexts, desktop layer, "
          "clean IPC stop, and unchanged wallpaper selections")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
