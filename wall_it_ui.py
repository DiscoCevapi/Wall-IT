"""Gallery-first GTK4 interface, shared by upstream and managed desktop launchers."""
from pathlib import Path
import json
import random
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from wall_it_library import (
    GenerationPool, SCALING, SORTS, TRANSITIONS, load_thumbnail, render_preview,
    scan_library, visible_paths,
)


CSS = """
window.wall-it { background-color: @theme_bg_color; }
.wall-it .library-title { font-size: 24px; font-weight: 800; }
.wall-it .section-title { font-size: 15px; font-weight: 700; }
.wall-it .muted { opacity: 0.65; }
.wall-it .target-card { padding: 12px 16px; border-radius: 12px;
    border: 1px solid alpha(@theme_fg_color, 0.12); background: transparent; }
.wall-it .target-card:checked { background: alpha(@accent_color, 0.14);
    border-color: @accent_color; }
.wall-it .wallpaper-card { padding: 8px; border-radius: 12px;
    background: alpha(@theme_fg_color, 0.035); }
.wall-it flowboxchild { padding: 3px; border-radius: 15px; }
.wall-it flowboxchild:selected { background: alpha(@accent_color, 0.24);
    outline: 2px solid @accent_color; outline-offset: -2px; }
.wall-it .inspector { background: alpha(@theme_fg_color, 0.035);
    border-left: 1px solid alpha(@theme_fg_color, 0.1); }
.wall-it .preview-frame { border-radius: 12px; background: #111116; }
.wall-it .primary-action { padding: 12px 18px; font-weight: 700; border-radius: 10px; }
.wall-it .status-strip { padding: 9px 18px;
    border-top: 1px solid alpha(@theme_fg_color, 0.1); }
.wall-it .preference-group { padding: 16px; border-radius: 12px;
    background: alpha(@theme_fg_color, 0.04); }
"""


def label(text, css=None, wrap=False):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(wrap)
    if wrap:
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(32)
    if css:
        widget.add_css_class(css)
    return widget


def button(icon, tooltip, callback, text=None):
    widget = Gtk.Button()
    if text:
        child = Gtk.Box(spacing=6)
        child.append(Gtk.Image.new_from_icon_name(icon))
        child.append(Gtk.Label(label=text))
        widget.set_child(child)
    else:
        widget.set_icon_name(icon)
    widget.set_tooltip_text(tooltip)
    widget.connect("clicked", callback)
    return widget


def dropdown(options, current=None):
    widget = Gtk.DropDown.new_from_strings([title for _, title in options])
    keys = [key for key, _ in options]
    widget.set_selected(keys.index(current) if current in keys else 0)
    widget.set_hexpand(True)
    return widget


def selected_key(widget, options):
    index = widget.get_selected()
    return options[index][0] if index < len(options) else options[0][0]


def margins(widget, amount):
    for edge in ("top", "bottom", "start", "end"):
        getattr(widget, "set_margin_" + edge)(amount)


class Gallery(Gtk.ScrolledWindow):
    """Ordered placeholders keep asynchronous thumbnail completion from sorting."""
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.wallpapers = []
        self.selected_wallpaper_path = None
        self.selected_wallpapers = set()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.scan_worker = GenerationPool(GLib.idle_add, workers=1)
        self.worker = GenerationPool(GLib.idle_add, workers=4)
        self.flowbox = Gtk.FlowBox()
        self.flowbox.set_valign(Gtk.Align.START)
        self.flowbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flowbox.set_activate_on_single_click(False)
        self.flowbox.set_min_children_per_line(1)
        self.flowbox.set_max_children_per_line(8)
        self.flowbox.set_row_spacing(10)
        self.flowbox.set_column_spacing(10)
        margins(self.flowbox, 14)
        self.flowbox.connect("selected-children-changed", self.on_selection)
        self.flowbox.connect("child-activated", self.on_activate)
        self.stack = Gtk.Stack()
        self.stack.add_named(self.flowbox, "images")
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.empty.set_valign(Gtk.Align.CENTER)
        self.empty.set_halign(Gtk.Align.CENTER)
        margins(self.empty, 24)
        self.empty.append(Gtk.Image.new_from_icon_name("image-x-generic-symbolic"))
        self.empty_title = label("Your next view starts here", "section-title")
        self.empty.append(self.empty_title)
        self.empty_detail = label("Add images or drop a folder to build your collection.", "muted", True)
        self.empty.append(self.empty_detail)
        self.empty.append(button("list-add-symbolic", "Add wallpapers", app.open_import, "Add Wallpapers"))
        self.stack.add_named(self.empty, "empty")
        self.set_child(self.stack)
        drop = Gtk.DropTarget.new(Gdk.FileList.__gtype__, Gdk.DragAction.COPY)
        drop.connect("drop", self.on_drop)
        self.add_controller(drop)

    def on_drop(self, target, files, x, y):
        self.app.import_paths([Path(f.get_path()) for f in files.get_files() if f.get_path()])
        return True

    def load_wallpapers(self):
        self.scan_worker.reset()
        self.worker.reset()
        self.app.update_status("Reading your wallpaper collection…")
        directory, extensions = self.app.config.wallpaper_dir, self.app.config.image_extensions

        def loaded(paths, error):
            if error:
                self.app.update_status(f"Could not read collection: {error}")
                return
            self.wallpapers = paths
            self.apply_filters()
        self.scan_worker.submit(lambda: scan_library(directory, extensions), loaded)

    def apply_filters(self, *_):
        self.worker.reset()
        previous = self.selected_wallpaper_path
        self.selected_wallpaper_path = None
        self.selected_wallpapers.clear()
        child = self.flowbox.get_first_child()
        while child:
            following = child.get_next_sibling()
            self.flowbox.remove(child)
            child = following
        paths = visible_paths(self.wallpapers, self.app.search.get_text(),
                              self.app.sort_dropdown.get_selected())
        self.app.collection_count.set_text(f"{len(paths)} of {len(self.wallpapers)} wallpapers")
        self.stack.set_visible_child_name("images" if paths else "empty")
        self.empty_title.set_text("No matching wallpapers" if self.wallpapers else "Your next view starts here")
        self.empty_detail.set_text("Try a different search." if self.wallpapers
                                   else "Add images or drop a folder to build your collection.")
        selected = None
        for path in paths:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("wallpaper-card")
            card.image_path = path
            picture = Gtk.Picture()
            picture.set_size_request(172, 108)
            picture.set_can_shrink(True)
            picture.set_content_fit(Gtk.ContentFit.COVER)
            picture.set_alternative_text(path.stem)
            card.append(picture)
            title = label(path.stem)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(22)
            card.append(title)
            detail = label("Loading…", "muted")
            card.append(detail)
            card.set_tooltip_text(path.name)
            self.flowbox.append(card)
            if path == previous:
                selected = card.get_parent()

            def work(path=path):
                return load_thumbnail(path, self.app.config.cache_dir / "thumbnails/gallery",
                                      size=(192, 120))

            def ready(result, error, picture=picture, detail=detail, path=path):
                if error or result[0] is None:
                    detail.set_text("Unable to load image")
                    return
                png, info = result
                picture.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(png)))
                detail.set_text(f"{info['width']} × {info['height']}")
            self.worker.submit(work, ready)
        if selected:
            self.flowbox.select_child(selected)
        else:
            self.app.selection_changed(None)
        self.app.update_status("Select an image to preview it. Double-click to apply.")

    def on_selection(self, flowbox):
        selected = flowbox.get_selected_children()
        self.selected_wallpaper_path = selected[0].get_child().image_path if selected else None
        self.selected_wallpapers = {self.selected_wallpaper_path} if selected else set()
        self.app.selection_changed(self.selected_wallpaper_path)

    def on_activate(self, flowbox, child):
        self.flowbox.select_child(child)
        self.app.apply_selected(None)

    def close_workers(self):
        self.scan_worker.close()
        self.worker.close()


class ModernWindow:
    """Mixin retaining the existing application's settings and backend adapters."""
    def init_ui(self):
        self.set_title("Wall-It")
        self.set_icon_name("com.wallit.app")
        self.set_default_size(1160, 790)
        self.set_size_request(460, 480)
        self.add_css_class("wall-it")
        self._closing = False
        self._applying = False
        self._narrow = False
        self._selected_image = None
        self._preview_ready = False
        self._weather_busy = False
        self._preview_worker = GenerationPool(GLib.idle_add, workers=1)
        self._import_worker = GenerationPool(GLib.idle_add, workers=1)
        self._monitor_worker = GenerationPool(GLib.idle_add, workers=1)
        self._action_worker = GenerationPool(GLib.idle_add, workers=1)
        self._monitors = []
        self._target = None
        self._monitor_initialized = False
        self._last_monitor_signature = None
        self._css_provider = None
        self._effect_options = [(key, title) for key, title in self.legacy.PhotoEffects.EFFECTS.items()]
        header = Gtk.HeaderBar()
        header.set_title_widget(label("Wall-It", "section-title"))
        header.pack_start(button("list-add-symbolic", "Import images or a folder", self.open_import, "Add"))
        header.pack_end(button("emblem-system-symbolic", "Preferences", self.show_preferences))
        header.pack_end(button("view-refresh-symbolic", "Refresh collection and displays", self.refresh_all))
        self.set_titlebar(header)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(root)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.header_area = top
        margins(top, 18)
        heading = Gtk.Box(spacing=10)
        heading.append(label("Make yourself at home.", "library-title"))
        top.append(heading)
        top.append(label("Choose a display, find a wallpaper, make it yours.", "muted"))
        self.target_box = Gtk.FlowBox()
        self.target_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.target_box.set_min_children_per_line(1)
        self.target_box.set_max_children_per_line(5)
        self.target_box.set_row_spacing(6)
        self.target_box.set_column_spacing(6)
        top.append(self.target_box)
        root.append(top)
        self.weather_controls = Gtk.Box(spacing=8)
        self.weather_controls.set_margin_start(18)
        self.weather_controls.set_margin_end(18)
        self.weather_controls.append(label("Weather", "muted"))
        self.weather_suggest_button = button(
            "weather-clear-symbolic", "Preview a weather-inspired wallpaper",
            self.preview_weather, "Suggest wallpaper")
        self.weather_controls.append(self.weather_suggest_button)
        self.weather_overlay_button = Gtk.Button(label="Start animation")
        self.weather_overlay_button.set_tooltip_text("Start or stop the animated desktop weather overlay")
        self.weather_overlay_button.connect("clicked", self.toggle_weather_overlay)
        self.weather_controls.append(self.weather_overlay_button)
        root.append(self.weather_controls)
        tools = Gtk.Box(spacing=8)
        self.library_tools = tools
        margins(tools, 14)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search your wallpapers")
        self.search.set_hexpand(True)
        tools.append(self.search)
        self.sort_dropdown = Gtk.DropDown.new_from_strings(SORTS)
        self.sort_dropdown.set_tooltip_text("Sort wallpapers")
        tools.append(self.sort_dropdown)
        tools.append(button("media-playlist-shuffle-symbolic", "Preview a random wallpaper",
                            self.preview_random))
        self.preview_button = button("view-reveal-symbolic", "Open wallpaper preview",
                                     lambda _: self.pages.set_visible_child_name("preview"))
        self.preview_button.set_visible(False)
        tools.append(self.preview_button)
        root.append(tools)
        self.pages = Gtk.Stack()
        self.pages.set_vexpand(True)
        self.pages.set_hhomogeneous(False)
        self.pages.connect("notify::visible-child-name", self.update_page_chrome)
        self.content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.grid_view = Gallery(self)
        self.content.append(self.grid_view)
        self.inspector = self.build_inspector()
        self.content.append(self.inspector)
        self.pages.add_named(self.content, "gallery")
        self.preview_page = Gtk.Box()
        self.pages.add_named(self.preview_page, "preview")
        root.append(self.pages)
        status = Gtk.Box(spacing=12)
        status.add_css_class("status-strip")
        self.status_label = label("Loading collection…")
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_hexpand(True)
        self.collection_count = label("", "muted")
        status.append(self.status_label)
        status.append(self.collection_count)
        root.append(status)
        self.search.connect("search-changed", self.grid_view.apply_filters)
        self.sort_dropdown.connect("notify::selected", self.grid_view.apply_filters)
        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", self.on_modern_key)
        self.add_controller(controller)
        self.apply_theme()
        self._layout_tick = self.add_tick_callback(self.adapt_layout)
        self._monitor_timer = GLib.timeout_add_seconds(5, self.refresh_monitors)
        self.refresh_monitors()

    def build_inspector(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.add_css_class("inspector")
        panel.set_hexpand(False)
        panel.set_size_request(330, -1)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        panel.append(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(body, 16)
        self.back_button = button("go-previous-symbolic", "Back to collection",
                                  lambda _: self.pages.set_visible_child_name("gallery"), "Collection")
        self.back_button.set_visible(False)
        body.append(self.back_button)
        body.append(label("YOUR PREVIEW", "muted"))
        self.preview_title = label("Find your next wallpaper", "section-title", True)
        body.append(self.preview_title)
        self.preview_frame = Gtk.AspectFrame()
        self.preview_frame.set_ratio(16 / 9)
        self.preview_frame.set_obey_child(False)
        self.preview_frame.add_css_class("preview-frame")
        self.preview_picture = Gtk.Picture()
        self.preview_picture.set_size_request(260, 150)
        self.preview_picture.set_can_shrink(True)
        self.preview_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.preview_picture.set_alternative_text("Selected wallpaper preview")
        self.preview_frame.set_child(self.preview_picture)
        body.append(self.preview_frame)
        self.preview_details = label("Select a wallpaper in the collection.", "muted", True)
        body.append(self.preview_details)
        self.preview_target = label("Detecting displays…", "muted", True)
        body.append(self.preview_target)
        self.scaling_dropdown = dropdown(SCALING, self.wallpaper_setter.get_wallpaper_scaling())
        self.effects_dropdown = dropdown(self._effect_options, self.wallpaper_setter.get_current_effect())
        self.transition_dropdown = dropdown(TRANSITIONS, self.wallpaper_setter.get_transition_effect())
        for title, widget in (("Fit", self.scaling_dropdown), ("Photo effect", self.effects_dropdown),
                              ("Transition", self.transition_dropdown)):
            body.append(label(title))
            body.append(widget)
        self.scaling_dropdown.connect("notify::selected", self.preview_changed)
        self.effects_dropdown.connect("notify::selected", self.preview_changed)
        self.apply_button = Gtk.Button(label="Apply Wallpaper")
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.add_css_class("primary-action")
        self.apply_button.set_sensitive(False)
        self.apply_button.connect("clicked", self.apply_selected)
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        margins(footer, 16)
        footer.append(self.apply_button)
        self.busy = Gtk.Spinner()
        self.busy.set_visible(False)
        footer.append(self.busy)
        footer.append(label("Preview only. Your desktop changes when you apply.", "muted", True))
        self.remove_button = button("user-trash-symbolic", "Move this image out of your collection",
                                    self.remove_selected, "Remove from collection…")
        self.remove_button.set_sensitive(False)
        body.append(self.remove_button)
        scroll.set_child(body)
        panel.append(footer)
        return panel

    def adapt_layout(self, widget, clock):
        if self._closing:
            return False
        width = self.get_width()
        narrow = 0 < width < 900
        if narrow != self._narrow:
            self._narrow = narrow
            if narrow:
                self.content.remove(self.inspector)
                self.inspector.set_hexpand(True)
                self.preview_page.append(self.inspector)
            else:
                self.preview_page.remove(self.inspector)
                self.inspector.set_hexpand(False)
                self.content.append(self.inspector)
            self.preview_button.set_visible(narrow)
            self.back_button.set_visible(narrow)
            self.pages.set_visible_child_name("gallery")
            self.update_page_chrome()
        return True

    def update_page_chrome(self, *_):
        previewing = self._narrow and self.pages.get_visible_child_name() == "preview"
        self.header_area.set_visible(not previewing)
        self.library_tools.set_visible(not previewing)

    def refresh_monitors(self):
        if self._closing:
            return False
        if self._monitor_worker.pending:
            return True

        def ready(monitors, error):
            if error:
                self.update_status(f"Could not detect displays: {error}")
                return
            try:
                saved_images = self.config.monitor_wallpapers_file.read_text()
            except OSError:
                saved_images = ""
            signature = json.dumps((monitors, saved_images), sort_keys=True)
            if signature == self._last_monitor_signature:
                return
            self._last_monitor_signature = signature
            self._monitors = monitors
            names = [m.get("connector") or m.get("name") for m in monitors]
            if (not self._monitor_initialized
                    or (self._target is None and len(names) < 2)):
                self._target = names[0] if names else None
            self._monitor_initialized = True
            self.rebuild_targets()
        self._monitor_worker.submit(
            lambda: self.backend_manager.get_monitors() if self.backend_manager else [], ready)
        return True

    def rebuild_targets(self):
        child = self.target_box.get_first_child()
        while child:
            following = child.get_next_sibling()
            self.target_box.remove(child)
            child = following
        first = None
        targets = [(m.get("connector") or m.get("name"), m) for m in self._monitors]
        if len(targets) > 1:
            targets.append((None, {"resolution": "Use this image everywhere"}))
        self._target_buttons = {}
        for name, info in targets:
            toggle = Gtk.ToggleButton()
            toggle.add_css_class("target-card")
            if first:
                toggle.set_group(first)
            else:
                first = toggle
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            text.append(label(name or "All displays", "section-title"))
            text.append(label(info.get("resolution", ""), "muted"))
            if name:
                current = self.current_for_output(name)
                text.append(label("Current · " + current.stem[:26] if current else "No saved wallpaper", "muted"))
            toggle.set_child(text)
            toggle.set_active(name == self._target)
            toggle.connect("toggled", self.select_target, name)
            self._target_buttons[name] = toggle
            self.target_box.append(toggle)
        self.preview_changed()

    def valid_target(self):
        return bool(self._monitors) and (self._target is None or any(
            (m.get("connector") or m.get("name")) == self._target for m in self._monitors))

    def current_for_output(self, output):
        try:
            records = json.loads(self.config.monitor_wallpapers_file.read_text())
            return Path(records[output]) if output in records else None
        except (OSError, ValueError, TypeError):
            return None

    def select_target(self, toggle, target):
        if toggle.get_active():
            self._target = target
            self.preview_changed()

    def monitor_size(self):
        monitor = next((m for m in self._monitors
                        if (m.get("connector") or m.get("name")) == self._target),
                       self._monitors[0] if self._monitors else {})
        if monitor.get("width") and monitor.get("height"):
            return int(monitor["width"]), int(monitor["height"])
        try:
            width, height = monitor.get("resolution", "1920x1080").split("x", 1)
            return int(width), int(height)
        except (ValueError, AttributeError):
            return 1920, 1080

    def selection_changed(self, path):
        self._selected_image = path
        self.remove_button.set_sensitive(path is not None and not self._applying)
        self.preview_title.set_text(path.stem if path else "Find your next wallpaper")
        self.preview_picture.set_paintable(None)
        self.preview_changed()

    def preview_changed(self, *_):
        self._preview_worker.reset()
        self._preview_ready = False
        target = self._target or "all displays"
        self.preview_target.set_text(f"Target: {target}" + (
            " · disconnected: choose an available display" if not self.valid_target() else (
            " · preview uses the first display's aspect ratio" if self._target is None else ""))
        )
        self.apply_button.set_label(f"Apply to {target}")
        self.apply_button.set_sensitive(False)
        path = self._selected_image
        if not path:
            self.preview_details.set_text("Select a wallpaper in the collection.")
            return
        size = self.monitor_size()
        self.preview_frame.set_ratio(size[0] / max(size[1], 1))
        self.preview_details.set_text("Rendering preview…")
        scaling = selected_key(self.scaling_dropdown, SCALING)
        effect = selected_key(self.effects_dropdown, self._effect_options)
        renderer = self.legacy.PhotoEffects.apply_effect

        def ready(result, error):
            if error:
                self.preview_details.set_text(f"Preview unavailable: {error}")
                return
            png, original = result
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(png))
            self.preview_picture.set_paintable(texture)
            self.preview_details.set_text(f"{original[0]} × {original[1]} · {path.suffix.lstrip('.').upper()}")
            self._preview_ready = True
            self.apply_button.set_sensitive(self.valid_target() and not self._applying)
        self._preview_worker.submit(lambda: render_preview(path, size, scaling, effect, renderer), ready)

    def apply_selected(self, _):
        if self._selected_image and not self._applying and self.valid_target():
            self.set_wallpaper_with_effect(self._selected_image, preview_options=True)

    def set_wallpaper_with_effect(self, image_path, effect=None, *, preview_options=False):
        """Snapshot target/options and make exactly one call to the existing setter."""
        if self._applying or not self.valid_target():
            return
        image_path = Path(image_path)
        target = self._target
        scaling = (selected_key(self.scaling_dropdown, SCALING) if preview_options
                   else self.wallpaper_setter.get_wallpaper_scaling())
        effect = effect or (selected_key(self.effects_dropdown, self._effect_options) if preview_options
                            else self.wallpaper_setter.get_current_effect())
        transition = (selected_key(self.transition_dropdown, TRANSITIONS) if preview_options
                      else self.wallpaper_setter.get_transition_effect())
        self._applying = True
        self.apply_button.set_sensitive(False)
        self.remove_button.set_sensitive(False)
        self.busy.set_visible(True)
        self.busy.start()
        self.update_status(f"Applying {image_path.name} to {target or 'all displays'}…")

        def done(success, error):
            if self._closing:
                return False
            self._applying = False
            self.busy.stop()
            self.busy.set_visible(False)
            self.remove_button.set_sensitive(self._selected_image is not None)
            self.apply_button.set_sensitive(self._preview_ready and self.valid_target())
            self.update_status(
                f"Applied to {target or 'all displays'} · {image_path.name}" if success
                else f"Could not apply wallpaper: {error or 'the backend reported a failure'}")
            if success:
                self.rebuild_targets()
            return False

        def work():
            try:
                self.wallpaper_setter.set_wallpaper_scaling(scaling)
                self.wallpaper_setter.set_transition_effect(transition)
                success = self.wallpaper_setter.set_wallpaper(image_path, target, transition, effect)
                GLib.idle_add(done, success, None)
            except Exception as error:
                GLib.idle_add(done, False, str(error))
        threading.Thread(target=work, name="wall-it-apply", daemon=True).start()

    def preview_random(self, _):
        paths = visible_paths(self.grid_view.wallpapers, self.search.get_text(),
                              self.sort_dropdown.get_selected())
        if not paths:
            return
        chosen = random.choice(paths)
        child = self.grid_view.flowbox.get_first_child()
        while child:
            if child.get_child().image_path == chosen:
                self.grid_view.flowbox.select_child(child)
                break
            child = child.get_next_sibling()
        if self._narrow:
            self.pages.set_visible_child_name("preview")

    def load_wallpapers(self):
        self.grid_view.load_wallpapers()

    def refresh_all(self, _):
        self.load_wallpapers()
        self._last_monitor_signature = None
        self.refresh_monitors()

    def update_enhanced_status(self):
        # Compatibility with the existing tray/timer; target feedback lives in cards.
        pass

    def set_auto_change(self, enabled):
        self.wallpaper_setter.set_auto_change_enabled(enabled)
        if enabled:
            self.wallpaper_timer.start(self.wallpaper_setter.get_auto_change_interval())
        else:
            self.wallpaper_timer.stop()
        if hasattr(self, "timer_switch"):
            self.timer_switch.set_active(enabled)

    def remove_selected(self, _):
        path = self._selected_image
        if path is None or self._applying:
            return
        dialog = Gtk.AlertDialog(message=f"Remove “{path.name}” from your collection?",
                                 detail="The image will be moved to the collection’s .removed folder, not permanently deleted.",
                                 modal=True)
        dialog.set_buttons(["Cancel", "Remove"])
        dialog.set_cancel_button(0)
        dialog.set_default_button(0)

        def response(dialog, result):
            try:
                if dialog.choose_finish(result) == 1:
                    self.remove_wallpaper_from_collection(path)
            except GLib.Error:
                pass
        dialog.choose(self, None, response)

    def open_import(self, _):
        dialog = Gtk.FileDialog()
        dialog.set_title("Add wallpapers")
        dialog.open_multiple(self, None, self.import_response, False)

    def open_folder_import(self, _):
        dialog = Gtk.FileDialog()
        dialog.set_title("Import a wallpaper folder")
        dialog.select_folder(self, None, self.import_response, True)

    def import_response(self, dialog, result, folder):
        try:
            if folder:
                files = [dialog.select_folder_finish(result)]
            else:
                model = dialog.open_multiple_finish(result)
                files = [model.get_item(i) for i in range(model.get_n_items())]
            self.import_paths([Path(f.get_path()) for f in files if f.get_path()])
        except GLib.Error:
            pass

    def import_paths(self, paths):
        import shutil
        directory, extensions = self.config.wallpaper_dir, self.config.image_extensions

        def work():
            copied = skipped = 0
            for path in paths:
                candidates = sorted(path.iterdir()) if path.is_dir() else [path]
                for source in candidates:
                    if not source.is_file() or source.suffix.lower() not in extensions:
                        continue
                    target = directory / source.name
                    if target.exists():
                        skipped += 1
                        continue
                    shutil.copy2(source, target)
                    copied += 1
            return copied, skipped

        def ready(result, error):
            if error:
                self.update_status(f"Import failed: {error}")
                return
            self.grid_view.load_wallpapers()
            self.update_status(f"Added {result[0]} wallpapers · skipped {result[1]} existing files")
        self.update_status("Importing wallpapers…")
        self._import_worker.submit(work, ready)

    def show_preferences(self, _=None):
        window = Gtk.Window(title="Wall-It Preferences", transient_for=self, modal=True)
        window.add_css_class("wall-it")
        window.set_default_size(500, 640)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        window.set_child(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        margins(body, 22)
        scroll.set_child(body)

        def group(title, description):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            box.add_css_class("preference-group")
            box.append(label(title, "section-title"))
            box.append(label(description, "muted", True))
            body.append(box)
            return box

        appearance = group("Appearance", "Follow your desktop, or choose a light or dark interface.")
        themes = (("system", "Follow desktop"), ("light", "Light"), ("dark", "Dark"))
        theme = dropdown(themes, self.wallpaper_setter.get_theme())
        def theme_changed(widget, _):
            self.wallpaper_setter.set_theme(selected_key(widget, themes))
            self.apply_theme()
        theme.connect("notify::selected", theme_changed)
        appearance.append(theme)
        colors = group("Dynamic colors", "Matugen follows the applied wallpaper. Previewing never recolors your desktop.")
        self.matugen_switch = Gtk.Switch()
        self.matugen_switch.set_halign(Gtk.Align.START)
        self.matugen_switch.set_active(self.wallpaper_setter.is_matugen_enabled())
        self.matugen_switch.connect("state-set", self.on_matugen_toggled)
        colors.append(self.matugen_switch)
        schemes = tuple(self.config.matugen_schemes.items())
        self.scheme_dropdown = dropdown(schemes, self.wallpaper_setter.get_matugen_scheme())
        self.scheme_dropdown.set_sensitive(self.matugen_switch.get_active())
        self.scheme_dropdown.connect("notify::selected", self.on_scheme_changed)
        colors.append(self.scheme_dropdown)
        timer = group("Automatic changes", "While Wall-It is running, shuffle wallpapers on the selected display.")
        self.timer_switch = Gtk.Switch()
        self.timer_switch.set_halign(Gtk.Align.START)
        self.timer_switch.set_active(self.wallpaper_setter.is_auto_change_enabled())
        self.timer_switch.connect("state-set", self.on_timer_toggled)
        timer.append(self.timer_switch)
        intervals = ((300, "Every 5 minutes"), (600, "Every 10 minutes"),
                     (900, "Every 15 minutes"), (1800, "Every 30 minutes"), (3600, "Every hour"))
        self.interval_dropdown = dropdown(intervals, self.wallpaper_setter.get_auto_change_interval())
        self.interval_dropdown.connect("notify::selected", self.on_interval_changed)
        self.interval_dropdown.set_sensitive(self.timer_switch.get_active())
        timer.append(self.interval_dropdown)
        shortcuts = group("Keyboard shortcuts", "The GUI targets the selected display. On Labwc, active-display shortcuts follow the mouse pointer.")
        modes = (("active", "Display under the pointer"), ("all", "All displays"))
        mode = dropdown(modes, self.wallpaper_setter.get_keybind_mode())
        mode.connect("notify::selected", lambda widget, _: self.wallpaper_setter.set_keybind_mode(
            selected_key(widget, modes)))
        shortcuts.append(mode)
        shortcuts.append(label("Ctrl+F  Search · F5  Refresh · Ctrl+Enter  Apply\nAlt+Left  Collection · F2  Preferences", "muted", True))
        more = group("Collection and advanced", str(self.config.wallpaper_dir))
        more.append(button("folder-open-symbolic", "Import all images from a folder",
                           self.open_folder_import, "Import Folder"))
        more.append(button("folder-symbolic", "Open wallpaper folder", self.on_folder_clicked, "Open Folder"))
        more.append(button("preferences-system-symbolic", "Tray and system information",
                           lambda _: self.legacy.WallpaperAppLegacy.show_settings_dialog(self),
                           "Tray & System Settings"))
        body.append(button("window-close-symbolic", "Close preferences", lambda _: window.close(), "Close"))
        window.present()

    def show_settings_dialog(self):
        self.show_preferences()

    def preview_weather(self, _):
        paths = list(self.grid_view.wallpapers)
        self.update_status("Finding a weather-inspired wallpaper…")

        def ready(path, error):
            if error or not path:
                self.update_status(f"Weather suggestion unavailable: {error or 'add wallpapers first'}")
                return
            self.search.set_text("")
            self.grid_view.apply_filters()
            child = self.grid_view.flowbox.get_first_child()
            while child:
                if child.get_child().image_path == path:
                    self.grid_view.flowbox.select_child(child)
                    break
                child = child.get_next_sibling()
            self.update_status("Weather-inspired preview ready. Apply when you like.")
        self._action_worker.submit(lambda: self.weather_sync.get_recommended_wallpaper(paths), ready)

    def toggle_weather_overlay(self, _):
        if self._weather_busy:
            return
        stopping = self.weather_animation.current_animation_type is not None
        self._weather_busy = True
        self.weather_overlay_button.set_sensitive(False)
        self.weather_overlay_button.set_label("Stopping…" if stopping else "Starting…")

        def work():
            if stopping:
                self.weather_animation.stop_animation()
                return False
            self.weather_animation.start_animation()
            process = self.weather_animation.overlay_process
            if process is None or process.poll() is not None:
                self.weather_animation.current_animation_type = None
                raise RuntimeError("Weather animation could not start; check the overlay dependency/logs")
            return True

        def ready(running, error):
            self._weather_busy = False
            self.weather_overlay_button.set_sensitive(True)
            self.weather_overlay_button.set_label("Stop animation" if running else "Start animation")
            self.update_status(str(error) if error else (
                "Weather animation started" if running else "Weather animation stopped"))
        self._action_worker.submit(work, ready)

    def on_random_clicked(self, _):
        # Tray's explicit random action still applies; the gallery shuffle previews.
        if self.grid_view.wallpapers:
            self.set_wallpaper_with_effect(random.choice(self.grid_view.wallpapers))

    def on_modern_key(self, controller, keyval, keycode, state):
        control = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if control and keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.search.grab_focus()
        elif control and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.apply_selected(None)
        elif keyval == Gdk.KEY_F5:
            self.refresh_all(None)
        elif keyval == Gdk.KEY_F2:
            self.show_preferences()
        elif keyval == Gdk.KEY_Left and state & Gdk.ModifierType.ALT_MASK:
            self.pages.set_visible_child_name("gallery")
        elif keyval == Gdk.KEY_Escape:
            self.pages.set_visible_child_name("gallery")
        else:
            return False
        return True

    def apply_theme(self):
        theme = self.wallpaper_setter.get_theme()
        settings = Gtk.Settings.get_default()
        if settings:
            if not hasattr(self, "_system_dark"):
                self._system_dark = settings.props.gtk_application_prefer_dark_theme
            settings.props.gtk_application_prefer_dark_theme = (
                self._system_dark if theme == "system" else theme == "dark")
        display = self.get_display()
        if self._css_provider:
            Gtk.StyleContext.remove_provider_for_display(display, self._css_provider)
        self._css_provider = Gtk.CssProvider()
        self._css_provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            display, self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def quit_application(self):
        if not self._closing:
            self._closing = True
            if self._monitor_timer:
                GLib.source_remove(self._monitor_timer)
            self.grid_view.close_workers()
            self._preview_worker.close()
            self._import_worker.close()
            self._monitor_worker.close()
            self._action_worker.close()
            if self._css_provider:
                Gtk.StyleContext.remove_provider_for_display(self.get_display(), self._css_provider)
        super().quit_application()


def install(gui):
    """Install once; managed launchers adapt setters before calling this."""
    if getattr(gui, "_modern_ui_installed", False):
        return
    legacy = gui.WallpaperApp
    gui.WallpaperAppLegacy = legacy

    class WallpaperWindow(ModernWindow, legacy):
        def __init__(self, application):
            self.legacy = gui
            super().__init__(application)

    gui.WallpaperApp = WallpaperWindow
    gui._modern_ui_installed = True
