"""Non-GTK library and preview helpers for Wall-It."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import hashlib
from pathlib import Path
import tempfile
import threading

from PIL import Image, ImageFilter, ImageOps


SCALING = (
    ("crop", "Fill screen"), ("fit", "Fit with borders"),
    ("fit-blur", "Fit with blurred background"), ("stretch", "Stretch"),
    ("no", "Original size"),
)
TRANSITIONS = (
    ("fade", "Fade"), ("simple", "Simple"), ("left", "Slide left"),
    ("right", "Slide right"), ("top", "Slide down"), ("bottom", "Slide up"),
    ("wipe", "Wipe"), ("wave", "Wave"), ("grow", "Grow"),
    ("center", "Center"), ("outer", "Outer"),
)
SORTS = ("Name A–Z", "Name Z–A", "Newest first")


def load_thumbnail(path, cache, size=(360, 230)):
    path, cache = Path(path), Path(cache)
    stat = path.stat()
    key = hashlib.sha256(
        f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{size}".encode()).hexdigest()
    target = cache / f"{key}.png"
    with Image.open(path) as original:
        info = {"width": original.width, "height": original.height}
        if target.is_file():
            return target.read_bytes(), info
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail(size, Image.Resampling.LANCZOS)
    data = BytesIO()
    image.save(data, "PNG")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache, prefix=".thumbnail-", delete=False) as output:
        temporary = Path(output.name)
        output.write(data.getvalue())
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return data.getvalue(), info


def scan_library(directory, extensions):
    """Return a deterministic collection; tolerate files removed mid-scan."""
    try:
        return sorted(
            (p for p in Path(directory).iterdir()
             if p.is_file() and p.suffix.lower() in extensions),
            key=lambda p: (p.name.casefold(), str(p)),
        )
    except FileNotFoundError:
        return []


def visible_paths(paths, query="", sort=0):
    words = query.casefold().split()
    result = [p for p in paths if all(word in p.name.casefold() for word in words)]
    if sort == 2:
        def modified(path):
            try:
                return -path.stat().st_mtime_ns, path.name.casefold(), str(path)
            except OSError:
                return 0, path.name.casefold(), str(path)
        return sorted(result, key=modified)
    return sorted(result, key=lambda p: (p.name.casefold(), str(p)), reverse=sort == 1)


class GenerationPool:
    """Bound worker count and discard deliveries from superseded requests.

    dispatch must enqueue its callback onto the UI's main thread. Futures never
    touch widgets. A running job can finish after cancellation, but cannot
    publish into a newer library/preview generation.
    """
    def __init__(self, dispatch, workers=4):
        self.dispatch = dispatch
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wall-it")
        self.generation = 0
        self.closed = False
        self.pending = set()
        self.lock = threading.RLock()

    def reset(self):
        with self.lock:
            self.generation += 1
            for future in tuple(self.pending):
                future.cancel()
            return self.generation

    def submit(self, work, deliver):
        with self.lock:
            if self.closed:
                return
            generation = self.generation
            future = self.executor.submit(work)
            self.pending.add(future)

        def completed(done):
            with self.lock:
                self.pending.discard(done)
                if done.cancelled() or self.closed or generation != self.generation:
                    return
            try:
                value, error = done.result(), None
            except Exception as exc:
                value, error = None, exc

            def publish():
                if not self.closed and generation == self.generation:
                    deliver(value, error)
                return False
            self.dispatch(publish)
        future.add_done_callback(completed)
        return future

    def close(self):
        with self.lock:
            self.closed = True
            self.reset()
        self.executor.shutdown(wait=False, cancel_futures=True)


def preview_size(width, height, limit=900):
    factor = min(limit / max(width, 1), limit / max(height, 1), 1)
    return max(1, round(width * factor)), max(1, round(height * factor))


def render_preview(path, monitor_size, scaling, effect="none", effect_renderer=None):
    """Render only a bounded preview image; never change saved preferences."""
    width, height = monitor_size
    size = preview_size(width, height)
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        original_size = image.size
        image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
    if effect != "none" and effect_renderer is not None:
        with tempfile.TemporaryDirectory(prefix="wall-it-preview-") as name:
            directory = Path(name)
            source = directory / "preview.png"
            image.save(source)
            rendered = Path(effect_renderer(source, effect, directory))
            if rendered == source:
                raise RuntimeError(f"Could not preview effect: {effect}")
            with Image.open(rendered) as processed:
                image = processed.convert("RGB")
    if scaling == "crop":
        canvas = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
    elif scaling == "stretch":
        canvas = image.resize(size, Image.Resampling.LANCZOS)
    else:
        if scaling == "fit-blur":
            canvas = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
            canvas = canvas.filter(ImageFilter.GaussianBlur(24))
            canvas = Image.blend(canvas, Image.new("RGB", size), 0.25)
        else:
            canvas = Image.new("RGB", size, "#111116")
        if scaling == "no":
            factor = size[0] / max(width, 1)
            target = (max(1, round(original_size[0] * factor)),
                      max(1, round(original_size[1] * factor)))
            # Crop oversized original-size images before allocating a preview.
            if target[0] > size[0] or target[1] > size[1]:
                crop_w = min(image.width, image.width * size[0] / target[0])
                crop_h = min(image.height, image.height * size[1] / target[1])
                left, top = (image.width - crop_w) / 2, (image.height - crop_h) / 2
                image = image.crop((left, top, left + crop_w, top + crop_h))
            image = image.resize((min(target[0], size[0]), min(target[1], size[1])),
                                 Image.Resampling.LANCZOS)
        else:
            image = ImageOps.contain(image, size, method=Image.Resampling.LANCZOS)
        canvas.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    result = BytesIO()
    canvas.save(result, format="PNG")
    return result.getvalue(), original_size
