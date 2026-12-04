import importlib.util
from io import BytesIO
import os
from pathlib import Path
import threading
import time

from PIL import Image
import pytest

spec = importlib.util.spec_from_file_location(
    "wall_it_library", Path(__file__).resolve().parents[1] / "wall_it_library.py")
library = importlib.util.module_from_spec(spec)
spec.loader.exec_module(library)


def test_scan_filters_and_sorts_without_hidden_removed_folder(tmp_path):
    for name in ("z.png", "Alpha.JPG", "notes.txt"):
        (tmp_path / name).touch()
    (tmp_path / ".removed").mkdir()
    (tmp_path / ".removed/old.png").touch()
    assert [p.name for p in library.scan_library(tmp_path, {".jpg", ".png"})] == ["Alpha.JPG", "z.png"]
    assert library.scan_library(tmp_path / "missing", {".png"}) == []


def test_search_and_sort_are_deterministic(tmp_path):
    paths = [tmp_path / name for name in ("Z blue sky.png", "a blue sky.jpg", "green.png")]
    for index, path in enumerate(paths):
        path.touch()
        os.utime(path, ns=(index + 1, index + 1))
    assert library.visible_paths(paths, "BLUE sky") == [paths[1], paths[0]]
    assert library.visible_paths(paths, "", 1) == [paths[0], paths[2], paths[1]]
    assert library.visible_paths(paths, "", 2) == list(reversed(paths))


@pytest.mark.parametrize("scaling", [key for key, _ in library.SCALING])
def test_preview_is_bounded_and_does_not_modify_source(tmp_path, scaling):
    source = tmp_path / "source.png"
    Image.new("RGB", (1200, 800), "red").save(source)
    before = source.read_bytes(), source.stat().st_mtime_ns
    png, original = library.render_preview(source, (3440, 1440), scaling)
    with Image.open(BytesIO(png)) as preview:
        assert preview.size == library.preview_size(3440, 1440)
    assert original == (1200, 800)
    assert before == (source.read_bytes(), source.stat().st_mtime_ns)


def test_fit_blur_has_filled_background_and_fit_has_borders(tmp_path):
    source = tmp_path / "square.png"
    Image.new("RGB", (300, 300), "red").save(source)
    fit, _ = library.render_preview(source, (800, 400), "fit")
    blurred, _ = library.render_preview(source, (800, 400), "fit-blur")
    with Image.open(BytesIO(fit)) as a, Image.open(BytesIO(blurred)) as b:
        assert a.getpixel((0, 0)) == (17, 17, 22)
        assert b.getpixel((0, 0))[0] > 100


def test_effect_preview_uses_small_temporary_image_and_cleans_up(tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (3000, 2000), "red").save(source)
    directories = []

    def effect(path, name, directory):
        assert name == "grayscale"
        directories.append(directory)
        with Image.open(path) as image:
            assert max(image.size) <= 1200
            target = directory / "effect.png"
            image.convert("L").convert("RGB").save(target)
        return target
    png, _ = library.render_preview(source, (800, 400), "crop", "grayscale", effect)
    with Image.open(BytesIO(png)) as image:
        r, g, b = image.getpixel((200, 200))
        assert r == g == b
    assert all(not directory.exists() for directory in directories)


def test_thumbnail_cache_tracks_source_changes_and_requested_size(tmp_path):
    source, cache = tmp_path / "image.png", tmp_path / "cache"
    Image.new("RGB", (800, 400), "red").save(source)
    a, info = library.load_thumbnail(source, cache, (200, 100))
    assert info == {"width": 800, "height": 400}
    with Image.open(BytesIO(a)) as image:
        assert image.size == (200, 100)
    assert library.load_thumbnail(source, cache, (200, 100))[0] == a
    library.load_thumbnail(source, cache, (400, 200))
    assert len(list(cache.glob("*.png"))) == 2
    Image.new("RGB", (800, 400), "blue").save(source)
    b, _ = library.load_thumbnail(source, cache, (200, 100))
    assert b != a
    assert len(list(cache.glob("*.png"))) == 3
    assert not list(cache.glob(".thumbnail-*"))


def drain_until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert predicate()


def test_stale_delivery_is_rejected_even_if_already_queued():
    queued, delivered = [], []
    pool = library.GenerationPool(queued.append, workers=1)
    try:
        pool.submit(lambda: "old", lambda value, error: delivered.append(value))
        drain_until(lambda: bool(queued))
        pool.reset()
        queued.pop(0)()
        assert delivered == []
        pool.submit(lambda: "new", lambda value, error: delivered.append(value))
        drain_until(lambda: bool(queued))
        queued.pop(0)()
        assert delivered == ["new"]
    finally:
        pool.close()


def test_worker_concurrency_is_bounded_and_close_rejects_delivery():
    started, release = threading.Event(), threading.Event()
    active = [0, 0]
    lock = threading.Lock()
    queued = []
    pool = library.GenerationPool(queued.append, workers=2)

    def work():
        with lock:
            active[0] += 1
            active[1] = max(active)
            if active[0] == 2:
                started.set()
        release.wait(3)
        with lock:
            active[0] -= 1
    try:
        for _ in range(20):
            pool.submit(work, lambda *_: pytest.fail("closed worker published"))
        assert started.wait(2)
        assert active[1] == 2
        pool.close()
    finally:
        release.set()
        pool.close()
    drain_until(lambda: not pool.pending)
    for publish in queued:
        publish()
