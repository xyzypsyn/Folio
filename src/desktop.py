"""Native GTK editor for Folio. GTK is imported only when this command runs."""

import json
import html
import re
from io import BytesIO
import tempfile
from html.parser import HTMLParser
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from .desktop_model import (
    build_published, create_project, deploy_published, deployment_target,
    create_post_items, default_post_slug, list_posts, load_text_post, open_project,
    html_to_plain_text, post_history, project_media_path, restore_post, save_post_metadata,
    save_rich_text_post, save_text_post,
)
from .frontmatter import SourceError
from .image_import import normalize_image
from .limits import MAX_DEPLOYED_FILE_BYTES, MAX_IMAGE_IMPORT_BYTES
from .parser import sanitize_document_html
from .preview_server import LocalPreviewServer
from .submissions import list_submissions
from .site_settings import project_settings, save_project_settings
from .youtube import extract_youtube_video_id
from .workspaces import load_workspace_state


class _BufferHTMLParser(HTMLParser):
    """Render safe HTML tags into GTK TextBuffer formatting tags."""

    def __init__(self, buffer, offset=None, links=None):
        super().__init__(convert_charrefs=True)
        self.buffer = buffer
        self.insert_offset = buffer.get_char_count() if offset is None else offset
        self.links = links if links is not None else {}
        self.active = []
        self.starts = []
        self.link_index = len(self.links)
        self.list_stack = []

    def _insert(self, text):
        if not text:
            return
        start = self.insert_offset
        self.buffer.insert(self.buffer.get_iter_at_offset(start), text)
        self.insert_offset += len(text)
        end = self.buffer.get_iter_at_offset(self.insert_offset)
        for tag_name in self.active:
            tag = self.buffer.get_tag_table().lookup(tag_name)
            if tag:
                first = self.buffer.get_iter_at_offset(start)
                self.buffer.apply_tag(tag, first, end)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "br":
            self._insert("\n")
            return
        if tag in {"p", "div", "h1", "h2", "h3", "blockquote", "li"} and self.insert_offset:
            previous = self.buffer.get_iter_at_offset(self.insert_offset - 1).get_char()
            if previous != "\n":
                self._insert("\n")
        if tag == "li":
            if self.list_stack and self.list_stack[-1][0] == "ol":
                self.list_stack[-1][1] += 1
                self._insert(f"{self.list_stack[-1][1]}. ")
            else:
                self._insert("• ")
        elif tag in {"ul", "ol"}:
            self.list_stack.append([tag, 0])
        style = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "u": "underline"}.get(tag)
        if tag == "a":
            href = dict(attrs).get("href", "")
            if isinstance(href, str) and href:
                style = f"link_{self.link_index}"
                self.link_index += 1
                self.links[style] = href
                self.buffer.create_tag(
                    style, underline=1, foreground="#1769aa",
                )
        if tag in {"h1", "h2", "h3"}:
            style = "heading"
        if style:
            self.starts.append((tag, style, self.insert_offset))
            self.active.append(style)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"ul", "ol"}:
            if self.list_stack:
                self.list_stack.pop()
        for index in range(len(self.starts) - 1, -1, -1):
            if self.starts[index][0] == tag:
                _, style, start = self.starts.pop(index)
                if style in self.active:
                    self.active.remove(style)
                end = self.insert_offset
                first = self.buffer.get_iter_at_offset(start)
                last = self.buffer.get_iter_at_offset(end)
                gtk_tag = self.buffer.get_tag_table().lookup(style)
                if gtk_tag and end > start:
                    self.buffer.apply_tag(gtk_tag, first, last)
                break
        if tag in {"p", "div", "h1", "h2", "h3", "blockquote", "li"}:
            self._insert("\n")

    def handle_data(self, data):
        self._insert(data)


def run_desktop(project: Path | None = None) -> int:
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        raise SourceError(
            "The native editor needs GTK 4, libadwaita, and python3-gi"
        ) from exc

    class FolioWindow(Adw.ApplicationWindow):
        def __init__(self, application):
            super().__init__(application=application, title="Folio")
            self.set_default_size(1480, 900)
            self.project = None
            self.record = None
            self.pending_items = []
            self.clean_values = None
            self.selected_slug = None
            self.restoring_selection = False
            self.allow_close = False
            self.deployment_in_progress = False
            self.build_in_progress = False
            self.build_request = 0
            self.preview_server = None
            self.preview_directory = None
            self.slug_auto = False
            self.slug_time = None
            self.updating_slug = False
            self.overview_audio_players = []
            self.primary_text_item = None
            self.rich_text_mode = False
            self.import_tempdir = tempfile.TemporaryDirectory(prefix="folio-image-import-")
            self.import_index = 0
            self.submissions_window = None
            self.submissions_page = 1
            self.submissions_request = 0

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.set_content(root)
            header = Gtk.HeaderBar()
            root.append(header)
            header.set_title_widget(Gtk.Label(label="Folio"))

            self.path_entry = Gtk.Entry(hexpand=True, halign=Gtk.Align.FILL)
            self.path_entry.set_placeholder_text("Site project folder")
            if project:
                self.path_entry.set_text(str(project))
            header.pack_start(self.path_entry)
            self.recent_projects_menu = Gtk.MenuButton(label="Recent projects", sensitive=False)
            self.recent_projects_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=4,
                margin_top=8, margin_bottom=8, margin_start=8, margin_end=8,
            )
            self.recent_projects_menu.set_popover(Gtk.Popover(child=self.recent_projects_box))
            header.pack_start(self.recent_projects_menu)
            choose_button = Gtk.Button(label="Choose folder")
            choose_button.connect("clicked", self.choose_folder)
            header.pack_start(choose_button)
            open_button = Gtk.Button(label="Open")
            open_button.connect("clicked", self.open_project)
            header.pack_start(open_button)
            create_button = Gtk.Button(label="Create site")
            create_button.connect("clicked", self.create_site)
            header.pack_start(create_button)

            self.new_button = Gtk.Button(label="New post", sensitive=False)
            self.new_button.connect("clicked", self.new_post)
            header.pack_end(self.new_button)

            main = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, wide_handle=True)
            main.set_position(270)
            main.set_resize_start_child(True)
            main.set_shrink_start_child(False)
            main.set_resize_end_child(True)
            main.set_shrink_end_child(True)
            root.append(main)
            main.set_vexpand(True)
            sidebar = Gtk.ScrolledWindow(min_content_width=230)
            main.set_start_child(sidebar)
            sidebar_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            sidebar_content.set_margin_top(10)
            sidebar_content.set_margin_bottom(10)
            sidebar_content.set_margin_start(10)
            sidebar_content.set_margin_end(10)
            self.post_search = Gtk.SearchEntry(placeholder_text="Search posts")
            self.post_search.connect("search-changed", self.filter_posts)
            sidebar_content.append(self.post_search)
            self.post_page_size = 100
            self.post_visible_count = self.post_page_size
            self.all_posts = []
            self.post_list = Gtk.ListBox()
            self.post_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
            self.post_list.connect("row-selected", self.select_post)
            post_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
            post_scroll.set_child(self.post_list)
            sidebar_content.append(post_scroll)
            self.post_count_label = Gtk.Label(xalign=0, wrap=True)
            sidebar_content.append(self.post_count_label)
            self.load_more_posts_button = Gtk.Button(label="Show more posts")
            self.load_more_posts_button.connect("clicked", self.load_more_posts)
            sidebar_content.append(self.load_more_posts_button)
            sidebar.set_child(sidebar_content)

            editor_column = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True, vexpand=True,
            )
            main.set_end_child(editor_column)
            self.fixed_actions = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=3,
                margin_top=6, margin_bottom=6, margin_start=16, margin_end=16,
            )
            editor_column.append(self.fixed_actions)
            editor_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
            editor_scroll.set_min_content_width(0)
            editor_column.append(editor_scroll)
            editor = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=12,
                hexpand=True,
                margin_top=16, margin_bottom=16,
                margin_start=20, margin_end=20,
            )
            editor_scroll.set_child(editor)

            self.title_entry = self.field(editor, "Title")
            self.slug_entry = self.field(editor, "Slug")
            self.summary_entry = self.field(editor, "Summary")
            self.title_entry.connect("changed", self.title_changed)
            self.slug_entry.connect("changed", self.slug_changed)
            content_header = Gtk.Box(spacing=12)
            self.body_label = Gtk.Label(label="Post content", xalign=0, hexpand=True)
            content_header.append(self.body_label)
            self.add_item_button = Gtk.MenuButton(label="Add item")
            item_menu = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=6,
                margin_top=8, margin_bottom=8,
                margin_start=8, margin_end=8,
            )
            for label, callback in (
                ("YouTube video…", self.add_youtube_dialog),
                ("Gallery images…", self.choose_gallery),
                ("Audio file…", self.choose_audio),
                ("Document…", self.choose_document),
                ("Text block", self.add_text_item),
                ("HTML code…", self.add_html_dialog),
            ):
                choice = Gtk.Button(label=label)
                choice.connect("clicked", callback)
                item_menu.append(choice)
            self.add_item_button.set_popover(Gtk.Popover(child=item_menu))
            content_header.append(self.add_item_button)
            editor.append(content_header)
            self.items_overview = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=10, visible=False,
            )
            editor.append(self.items_overview)
            body_scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=250)
            self.body_scroll = body_scroll
            self.body = Gtk.TextView(
                wrap_mode=Gtk.WrapMode.WORD_CHAR,
                hexpand=True,
                halign=Gtk.Align.FILL,
            )
            self.body.set_top_margin(8)
            self.body.set_bottom_margin(8)
            self.body.set_left_margin(8)
            self.body.set_right_margin(8)
            self.body_buffer = self.body.get_buffer()
            self.body_buffer.create_tag("bold", weight=Pango.Weight.BOLD)
            self.body_buffer.create_tag("italic", style=Pango.Style.ITALIC)
            self.body_buffer.create_tag("underline", underline=Pango.Underline.SINGLE)
            self.body_buffer.create_tag("heading", weight=Pango.Weight.BOLD, size_points=20)
            self.html_links = {}
            self.pasted_html = None
            self.body_buffer.connect("changed", self.body_changed)
            paste_keys = Gtk.EventControllerKey()
            paste_keys.connect("key-pressed", self.handle_editor_key)
            self.body.add_controller(paste_keys)
            body_scroll.set_child(self.body)
            editor.append(body_scroll)

            self.fixed_actions.append(Gtk.Label(label="Post actions", xalign=0))
            post_actions = Gtk.Box(spacing=10)
            self.fixed_actions.append(post_actions)
            self.published = Gtk.CheckButton(label="Published")
            post_actions.append(self.published)
            self.save_button = Gtk.Button(label="Save post", sensitive=False)
            self.save_button.add_css_class("suggested-action")
            self.save_button.connect("clicked", self.save_post)
            post_actions.append(self.save_button)
            self.history_button = Gtk.Button(label="Revision history", sensitive=False)
            self.history_button.connect("clicked", self.show_history)
            post_actions.append(self.history_button)
            self.fixed_actions.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
            self.fixed_actions.append(Gtk.Label(label="Site actions", xalign=0))
            site_actions = Gtk.Box(spacing=10)
            self.fixed_actions.append(site_actions)
            self.build_button = Gtk.Button(label="Build site", sensitive=False)
            self.build_button.connect("clicked", self.build_site)
            site_actions.append(self.build_button)
            self.preview_button = Gtk.Button(label="Open preview", sensitive=False)
            self.preview_button.connect("clicked", self.open_preview)
            site_actions.append(self.preview_button)
            self.deploy_button = Gtk.Button(label="Deploy to Pages", sensitive=False)
            self.deploy_button.connect("clicked", self.confirm_deploy)
            site_actions.append(self.deploy_button)
            self.submissions_button = Gtk.Button(label="Submissions", sensitive=False)
            self.submissions_button.connect("clicked", self.open_submissions)
            site_actions.append(self.submissions_button)
            self.settings_button = Gtk.Button(label="Site settings…", sensitive=False)
            self.settings_button.connect("clicked", self.open_site_settings)
            site_actions.append(self.settings_button)
            self.status = Gtk.Label(xalign=0, wrap=True)
            editor.append(self.status)
            self.refresh_recent_projects()
            self.set_editable(False)
            self.connect("close-request", self.close_requested)

            if project:
                self.open_project()

        @staticmethod
        def field(container, label):
            container.append(Gtk.Label(label=label, xalign=0))
            entry = Gtk.Entry()
            entry.set_hexpand(True)
            entry.set_halign(Gtk.Align.FILL)
            container.append(entry)
            return entry

        def report(self, message):
            self.status.set_text(message)

        def refresh_recent_projects(self):
            while child := self.recent_projects_box.get_first_child():
                self.recent_projects_box.remove(child)
            try:
                recent = load_workspace_state().get("recent_projects", [])
            except SourceError as exc:
                self.recent_projects_menu.set_sensitive(False)
                self.report(str(exc))
                return
            valid_recent = [path for path in recent if isinstance(path, str)]
            self.recent_projects_menu.set_sensitive(bool(valid_recent))
            if not valid_recent:
                self.recent_projects_box.append(Gtk.Label(label="No recent projects", xalign=0))
                return
            for project_path in valid_recent:
                path = Path(project_path)
                button = Gtk.Button(label=path.name or str(path), halign=Gtk.Align.FILL)
                button.set_tooltip_text(project_path)
                button.connect("clicked", self.open_recent_project, project_path)
                self.recent_projects_box.append(button)

        def open_recent_project(self, _button, project_path):
            self.path_entry.set_text(project_path)
            self.open_project()

        def filter_posts(self, _entry):
            self.post_visible_count = self.post_page_size
            self.render_posts()

        def title_changed(self, _entry):
            if self.slug_auto:
                self.update_default_slug()

        def slug_changed(self, _entry):
            if not self.updating_slug:
                self.slug_auto = False

        def update_default_slug(self):
            if not self.slug_auto:
                return
            self.updating_slug = True
            self.slug_entry.set_text(default_post_slug(self.title_entry.get_text(), self.slug_time))
            self.updating_slug = False

        def editor_values(self):
            buffer = self.body.get_buffer()
            return (
                self.title_entry.get_text(), self.slug_entry.get_text(),
                self.summary_entry.get_text(),
                self.pasted_html or self.buffer_html(),
                self.published.get_active(),
                json.dumps(self.pending_items, sort_keys=True, ensure_ascii=False),
            )

        def body_changed(self, _buffer):
            self.pasted_html = None

        def handle_editor_key(self, _controller, keyval, _keycode, state):
            if keyval == Gdk.KEY_v and state & Gdk.ModifierType.CONTROL_MASK:
                clipboard = self.get_clipboard()
                clipboard.read_async(
                    ["text/html", "text/plain"], 0, None,
                    self.clipboard_stream_ready,
                )
                return True
            return False

        def clipboard_stream_ready(self, clipboard, result):
            try:
                stream, mime_type = clipboard.read_finish(result)
                stream.read_bytes_async(
                    8 * 1024 * 1024, 0, None,
                    lambda source, read_result: self.clipboard_bytes_ready(
                        source, read_result, mime_type,
                    ),
                )
            except GLib.Error as exc:
                self.report(f"Could not read clipboard: {exc}")

        def clipboard_bytes_ready(self, stream, result, mime_type):
            try:
                data = stream.read_bytes_finish(result).get_data().decode("utf-8")
                if mime_type == "text/html":
                    safe_html = sanitize_document_html(data)
                    if not html_to_plain_text(safe_html).strip():
                        raise SourceError("Clipboard HTML has no readable text")
                else:
                    safe_html = None
                    if not data:
                        return
                buffer = self.body.get_buffer()
                bounds = buffer.get_selection_bounds()
                selected_all = False
                if len(bounds) == 3 and bounds[0]:
                    start, end = bounds[1], bounds[2]
                    selected_all = start.get_offset() == 0 and end.get_offset() == buffer.get_char_count()
                    buffer.delete(start, end)
                elif len(bounds) == 2:
                    selected_all = bounds[0].get_offset() == 0 and bounds[1].get_offset() == buffer.get_char_count()
                    buffer.delete(bounds[0], bounds[1])
                replacing_all = selected_all or buffer.get_char_count() == 0
                if safe_html:
                    cursor = buffer.get_iter_at_mark(buffer.get_insert())
                    parser = _BufferHTMLParser(buffer, cursor.get_offset(), self.html_links)
                    parser.feed(safe_html)
                    parser.close()
                    buffer.place_cursor(buffer.get_iter_at_offset(parser.insert_offset))
                    self.rich_text_mode = True
                else:
                    buffer.insert_at_cursor(data if safe_html is None else "")
                self.pasted_html = safe_html if replacing_all else None
                self.report("Pasted sanitized rich text" if safe_html else "Pasted plain text")
            except (GLib.Error, UnicodeError, SourceError, ValueError) as exc:
                self.report(f"Could not paste clipboard content: {exc}")

        def populate_buffer_from_html(self, markup):
            buffer = self.body.get_buffer()
            buffer.set_text("")
            self.html_links = {}
            parser = _BufferHTMLParser(buffer, links=self.html_links)
            parser.feed(markup)
            parser.close()

        def load_text_into_buffer(self, item):
            if item.get("html"):
                self.populate_buffer_from_html(sanitize_document_html(item["html"]))
                self.pasted_html = sanitize_document_html(item["html"])
                self.rich_text_mode = True
            else:
                self.pasted_html = None
                self.rich_text_mode = False
                self.html_links = {}
                self.body.get_buffer().set_text(item.get("text", ""))

        def buffer_html(self):
            buffer = self.body.get_buffer()
            start = buffer.get_start_iter()
            end = buffer.get_end_iter()
            raw = buffer.get_text(start, end, False)
            lines = raw.split("\n")
            output = []
            offset = 0
            for line in lines:
                active = []
                chunks = []
                heading = False
                marker = ""
                if line.startswith("• "):
                    marker = "• "
                elif re.match(r"^[0-9]+\. ", line):
                    marker = line[:line.index(" ") + 1]
                content_line = line[len(marker):] if marker else line
                for char_index, char in enumerate(content_line, start=len(marker)):
                    iterator = buffer.get_iter_at_offset(offset + char_index)
                    names = {tag.get_property("name") for tag in iterator.get_tags()}
                    heading = heading or "heading" in names
                    desired = [
                        name for name in ("bold", "italic", "underline", *self.html_links)
                        if name in names
                    ]
                    common = 0
                    while common < min(len(active), len(desired)) and active[common] == desired[common]:
                        common += 1
                    for name in reversed(active[common:]):
                        chunks.append(self.inline_tag_close(name))
                    for name in desired[common:]:
                        chunks.append(self.inline_tag_open(name))
                    chunks.append(html.escape(char))
                    active = desired
                for name in reversed(active):
                    chunks.append(self.inline_tag_close(name))
                if marker:
                    list_tag = "ol" if marker[0].isdigit() else "ul"
                    if output and output[-1].startswith("<li data-list=\""):
                        previous = output[-1].split("\"", 2)[1]
                        if previous != list_tag:
                            output.append(f"</{previous}>")
                    if not output or not output[-1].startswith("<li data-list=\""):
                        output.append(f"<{list_tag}>")
                    output.append(f'<li data-list="{list_tag}">{"".join(chunks)}</li>')
                else:
                    if output and output[-1].startswith("<li data-list=\""):
                        previous = output[-1].split("\"", 2)[1]
                        output.append(f"</{previous}>")
                    tag = "h2" if heading else "p"
                    output.append(f"<{tag}>{''.join(chunks)}</{tag}>")
                offset += len(line) + 1
            if output and output[-1].startswith("<li data-list=\""):
                previous = output[-1].split("\"", 2)[1]
                output.append(f"</{previous}>")
            return "".join(output)

        def inline_tag_open(self, name):
            if name in self.html_links:
                href = html.escape(self.html_links[name], quote=True)
                return f'<a href="{href}">'
            return {"bold": "<strong>", "italic": "<em>", "underline": "<u>"}[name]

        def inline_tag_close(self, name):
            return "</a>" if name in self.html_links else {
                "bold": "</strong>", "italic": "</em>", "underline": "</u>"
            }[name]

        def primary_text_value(self, text):
            if not text.strip():
                raise SourceError("Post text cannot be empty")
            buffer = self.body.get_buffer()
            formatted = any(
                tag.get_property("name") in {"bold", "italic", "underline", "heading"}
                for offset in range(buffer.get_char_count())
                for tag in buffer.get_iter_at_offset(offset).get_tags()
            )
            existing_html = bool(
                self.record and self.record.get("desktop_editable")
                and "html" in self.record["items"][0]
            )
            if self.pasted_html or self.rich_text_mode or formatted or existing_html:
                return {"type": "text", "html": self.pasted_html or self.buffer_html()}
            return {"type": "text", "text": text}

        def mark_clean(self):
            self.clean_values = self.editor_values()

        def is_dirty(self):
            return self.clean_values is not None and self.editor_values() != self.clean_values

        def ask_to_leave(self, continuation):
            if not self.is_dirty():
                continuation("discard")
                return
            dialog = Gtk.AlertDialog(
                message="Save changes before continuing?",
                detail="Your current post has unsaved changes.",
            )
            dialog.set_buttons(["Cancel", "Discard", "Save"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(2)
            dialog.choose(self, None, lambda alert, result: self.leave_choice(alert, result, continuation))

        def leave_choice(self, dialog, result, continuation):
            try:
                choice = dialog.choose_finish(result)
            except GLib.Error:
                return
            if choice == 0:
                continuation("cancel")
            elif choice == 1:
                continuation("discard")
            elif choice == 2:
                if self.save_current_post():
                    continuation("saved")

        def close_requested(self, _window):
            if self.build_in_progress:
                self.report("Wait for the site build to finish before closing Folio")
                return True
            if self.allow_close or not self.is_dirty():
                self.stop_preview_server()
                self.stop_overview_audio()
                self.import_tempdir.cleanup()
                return False
            self.ask_to_leave(self.finish_close)
            return True

        def finish_close(self, _choice):
            self.allow_close = True
            self.close()

        def request_project(self, action):
            if self.build_in_progress:
                self.report("Wait for the site build to finish before changing projects")
                return
            self.ask_to_leave(lambda _choice: action())

        def choose_folder(self, _button):
            dialog = Gtk.FileDialog(title="Choose a Folio site project")
            dialog.select_folder(self, None, self.folder_chosen)

        def folder_chosen(self, dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except Exception:
                return
            self.path_entry.set_text(folder.get_path())
            self.open_project()

        def open_project(self, _button=None):
            self.request_project(self._open_project)

        def _open_project(self):
            try:
                if not self.path_entry.get_text().strip():
                    raise SourceError("Choose a site project folder")
                project_path = open_project(Path(self.path_entry.get_text()))
                self.activate_project(project_path)
                self.report(f"Opened {project_path}")
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))

        def create_site(self, _button):
            self.request_project(self._create_site)

        def _create_site(self):
            try:
                if not self.path_entry.get_text().strip():
                    raise SourceError("Enter a folder for the new site")
                project_path = create_project(Path(self.path_entry.get_text()))
                self.activate_project(project_path)
                self.report(f"Created {project_path}. Choose New post to begin.")
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))

        def activate_project(self, project_path):
            self.project = project_path
            self.refresh_recent_projects()
            self.record = None
            self.pending_items = []
            self.primary_text_item = None
            self.rich_text_mode = False
            self.render_item_overview()
            self.selected_slug = None
            self.path_entry.set_text(str(project_path))
            self.title_entry.set_text("")
            self.slug_entry.set_text("")
            self.summary_entry.set_text("")
            self.body.get_buffer().set_text("")
            self.body_scroll.set_visible(True)
            self.published.set_active(False)
            self.set_editable(False)
            self.mark_clean()
            self.refresh_posts()
            self.new_button.set_sensitive(True)
            self.build_button.set_sensitive(True)
            self.preview_button.set_sensitive(True)
            try:
                target = deployment_target(project_path)
            except SourceError:
                target = None
            self.deploy_button.set_sensitive(target is not None and not self.deployment_in_progress)
            self.submissions_button.set_sensitive(True)
            self.settings_button.set_sensitive(True)
            self.deploy_button.set_tooltip_text(
                "Build and deploy with Wrangler" if target else
                "Configure a Pages project in Folio Settings or with folio pages-create"
            )

        def refresh_posts(self):
            self.all_posts = list_posts(self.project)
            self.post_visible_count = self.post_page_size
            self.render_posts()

        def render_posts(self):
            selected_slug = self.selected_slug
            self.post_list.unselect_all()
            while row := self.post_list.get_row_at_index(0):
                self.post_list.remove(row)
            query = self.post_search.get_text().strip().casefold()
            matches = [
                post for post in self.all_posts
                if not query or query in (
                    f"{post['title']} {post['slug']} {post['status']}"
                ).casefold()
            ]
            visible = matches[:self.post_visible_count]
            for post in visible:
                label = Gtk.Label(
                    label=f"{post['title']}  ·  {post['status']}",
                    xalign=0, margin_top=8, margin_bottom=8,
                    margin_start=10, margin_end=10,
                )
                row = Gtk.ListBoxRow()
                row.post_slug = post["slug"]
                row.set_child(label)
                self.post_list.append(row)
            showing = len(visible)
            self.post_count_label.set_text(
                f"Showing {showing} of {len(matches)} posts"
                if query else f"Showing {showing} of {len(self.all_posts)} posts"
            )
            more = showing < len(matches)
            self.load_more_posts_button.set_visible(more)
            self.load_more_posts_button.set_label(
                f"Show next {min(self.post_page_size, len(matches) - showing)} posts"
            )
            if selected_slug:
                index = 0
                while row := self.post_list.get_row_at_index(index):
                    if row.post_slug == selected_slug:
                        self.restoring_selection = True
                        self.post_list.select_row(row)
                        self.restoring_selection = False
                        break
                    index += 1

        def load_more_posts(self, _button):
            self.post_visible_count += self.post_page_size
            self.render_posts()

        def open_site_settings(self, _button=None):
            if not self.project:
                return
            try:
                settings = project_settings(self.project)
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))
                return
            window = Gtk.Window(
                title="Site settings", transient_for=self, modal=True,
                default_width=520, default_height=680,
            )
            window.set_resizable(True)
            scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
            form = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=10,
                margin_top=18, margin_bottom=18, margin_start=18, margin_end=18,
            )
            scroll.set_child(form)
            window.set_child(scroll)
            form.append(Gtk.Label(
                label="These settings are saved in this site's config.toml.",
                xalign=0, wrap=True,
            ))
            title = self.field(form, "Site title")
            title.set_text(settings["site_title"])
            output = self.field(form, "Build output folder")
            output.set_text(settings["output"])
            email = self.field(form, "Contact email (optional)")
            email.set_text(settings["email"])
            phone = self.field(form, "Contact phone (optional)")
            phone.set_text(settings["phone"])
            dark_mode = Gtk.CheckButton(label="Use dark theme")
            dark_mode.set_active(settings["dark_mode"])
            form.append(dark_mode)
            submit_link = Gtk.CheckButton(label="Show submission link on the site")
            submit_link.set_active(settings["show_submit_link"])
            form.append(submit_link)
            form.append(Gtk.Label(
                label="When enabled, the built site includes submit.html and the "
                      "Cloudflare Pages Function. Configure its D1 binding in Cloudflare.",
                xalign=0, wrap=True,
            ))
            database = self.field(form, "Cloudflare D1 database name")
            database.set_text(settings["submissions_database"])
            pages_enabled = Gtk.CheckButton(label="Enable Cloudflare Pages deployment")
            pages_enabled.set_active(settings["pages_enabled"])
            form.append(pages_enabled)
            form.append(Gtk.Label(
                label="Wrangler login and a Pages project are required to deploy.",
                xalign=0, wrap=True,
            ))
            project_name = self.field(form, "Pages project name")
            project_name.set_text(settings["project_name"])
            branch = self.field(form, "Pages production branch")
            branch.set_text(settings["branch"] or "main")
            status = Gtk.Label(xalign=0, wrap=True)
            form.append(status)
            actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            form.append(actions)
            close_button = Gtk.Button(label="Close")
            close_button.connect("clicked", lambda _button: window.close())
            actions.append(close_button)
            save = Gtk.Button(label="Save settings")
            save.add_css_class("suggested-action")
            actions.append(save)

            def save_settings(_button):
                try:
                    save_project_settings(
                        self.project,
                        output=output.get_text(),
                        pages_enabled=pages_enabled.get_active(),
                        project_name=project_name.get_text(),
                        branch=branch.get_text(),
                        site_title=title.get_text(),
                        email=email.get_text(),
                        phone=phone.get_text(),
                        dark_mode=dark_mode.get_active(),
                        show_submit_link=submit_link.get_active(),
                        submissions_database=database.get_text(),
                    )
                    try:
                        target = deployment_target(self.project)
                    except SourceError:
                        target = None
                    self.deploy_button.set_sensitive(
                        target is not None and not self.deployment_in_progress
                    )
                    self.deploy_button.set_tooltip_text(
                        "Build and deploy with Wrangler" if target else
                        "Configure a Pages project in Site settings"
                    )
                    status.set_text("Settings saved.")
                    self.report("Site settings saved")
                except (OSError, SourceError, ValueError) as exc:
                    status.set_text(str(exc))

            save.connect("clicked", save_settings)
            window.present()

        def open_submissions(self, _button=None):
            if not self.project:
                return
            if self.submissions_window is None:
                window = Gtk.Window(
                    title="Site submissions", transient_for=self, modal=True
                )
                window.set_default_size(680, 560)
                layout = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=10,
                    margin_top=16, margin_bottom=16, margin_start=16, margin_end=16,
                )
                window.set_child(layout)
                self.submissions_status = Gtk.Label(xalign=0, wrap=True)
                layout.append(self.submissions_status)
                self.submissions_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
                self.submissions_list = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=10
                )
                self.submissions_scroll.set_child(self.submissions_list)
                layout.append(self.submissions_scroll)
                controls = Gtk.Box(spacing=8)
                layout.append(controls)
                self.submissions_previous = Gtk.Button(label="Newer", sensitive=False)
                self.submissions_previous.connect("clicked", self.submissions_newer)
                controls.append(self.submissions_previous)
                self.submissions_page_label = Gtk.Label(label="Page 1", hexpand=True)
                controls.append(self.submissions_page_label)
                self.submissions_next = Gtk.Button(label="Older", sensitive=False)
                self.submissions_next.connect("clicked", self.submissions_older)
                controls.append(self.submissions_next)
                refresh = Gtk.Button(label="Refresh")
                refresh.connect("clicked", lambda _button: self.load_submissions(1))
                controls.append(refresh)
                window.connect("close-request", self.close_submissions)
                self.submissions_window = window
            self.submissions_window.present()
            self.load_submissions(1)

        def close_submissions(self, _window):
            self.submissions_window = None
            self.submissions_request += 1
            return False

        def submissions_newer(self, _button):
            self.load_submissions(max(1, self.submissions_page - 1))

        def submissions_older(self, _button):
            self.load_submissions(self.submissions_page + 1)

        def load_submissions(self, page):
            if not self.project or not self.submissions_window:
                return
            project = self.project
            self.submissions_page = page
            self.submissions_request += 1
            request_id = self.submissions_request
            self.submissions_status.set_text("Loading submissions from Cloudflare…")
            self.submissions_previous.set_sensitive(False)
            self.submissions_next.set_sensitive(False)
            while child := self.submissions_list.get_first_child():
                self.submissions_list.remove(child)
            self.submissions_page_label.set_text(f"Page {page}")

            def worker():
                try:
                    records, has_next = list_submissions(project, page)
                    error = None
                except (OSError, SourceError, ValueError) as exc:
                    records, has_next, error = [], False, str(exc)
                GLib.idle_add(self.show_submissions_result, request_id, project,
                              page, records, has_next, error)

            threading.Thread(target=worker, daemon=True).start()

        def show_submissions_result(self, request_id, project, page, records, has_next, error):
            if (request_id != self.submissions_request or project != self.project
                    or not self.submissions_window):
                return GLib.SOURCE_REMOVE
            if error:
                self.submissions_status.set_text(error)
                self.submissions_previous.set_sensitive(page > 1)
                self.submissions_next.set_sensitive(False)
                return GLib.SOURCE_REMOVE
            self.submissions_status.set_text(
                f"{len(records)} submission{'s' if len(records) != 1 else ''} on this page"
                if records else "No submissions found on this page."
            )
            for record in records:
                card = Gtk.Frame(margin_start=2, margin_end=2)
                contents = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=6,
                    margin_top=10, margin_bottom=10, margin_start=12, margin_end=12,
                )
                card.set_child(contents)
                timestamp = Gtk.Label(label=str(record.get("created_at", "")), xalign=0)
                timestamp.add_css_class("heading")
                contents.append(timestamp)
                fields = record.get("fields", {})
                for key, value in fields.items():
                    if isinstance(value, (dict, list)):
                        value = json.dumps(value, ensure_ascii=False, indent=2)
                    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    name = Gtk.Label(label=str(key), xalign=0)
                    name.add_css_class("dim-label")
                    text = Gtk.Label(label=str(value), xalign=0, wrap=True, selectable=True)
                    text.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    row.append(name)
                    row.append(text)
                    contents.append(row)
                self.submissions_list.append(card)
            self.submissions_previous.set_sensitive(page > 1)
            self.submissions_next.set_sensitive(has_next)
            return GLib.SOURCE_REMOVE

        def new_post(self, _button):
            self.ask_to_leave(lambda _choice: self._new_post())

        def _new_post(self):
            self.post_list.unselect_all()
            self.record = None
            self.pending_items = []
            self.primary_text_item = None
            self.rich_text_mode = False
            self.render_item_overview()
            self.selected_slug = None
            self.title_entry.set_text("")
            self.slug_time = datetime.now(timezone.utc).replace(microsecond=0)
            self.slug_auto = True
            self.update_default_slug()
            self.summary_entry.set_text("")
            self.body.get_buffer().set_text("")
            self.body_scroll.set_visible(True)
            self.published.set_active(False)
            self.set_editable(True)
            self.mark_clean()
            self.report("New text post")

        def set_editable(self, editable):
            for widget in (self.title_entry, self.slug_entry, self.summary_entry, self.body):
                widget.set_editable(editable)
            self.published.set_sensitive(editable)
            self.save_button.set_sensitive(editable)
            self.history_button.set_sensitive(self.record is not None)
            self.add_item_button.set_sensitive(self.project is not None)

        def set_post_editable(self, text_editable):
            self.title_entry.set_editable(True)
            self.slug_entry.set_editable(False)
            self.summary_entry.set_editable(True)
            self.body.set_editable(text_editable)
            self.published.set_sensitive(True)
            self.save_button.set_sensitive(True)
            self.history_button.set_sensitive(True)
            self.add_item_button.set_sensitive(self.project is not None)

        def select_post(self, _list, row):
            if self.restoring_selection or row is None or self.project is None:
                return
            if self.is_dirty():
                requested_slug = row.post_slug

                def continue_selection(choice):
                    if choice == "cancel":
                        self.restore_selected_row()
                        self.report("Kept unsaved changes")
                        return
                    self.load_selected_post(requested_slug)

                self.ask_to_leave(continue_selection)
                return
            self.load_selected_post(row.post_slug)

        def restore_selected_row(self):
            index = 0
            while row := self.post_list.get_row_at_index(index):
                if row.post_slug == self.selected_slug:
                    self.restoring_selection = True
                    self.post_list.select_row(row)
                    self.restoring_selection = False
                    return
                index += 1
            self.restoring_selection = True
            self.post_list.unselect_all()
            self.restoring_selection = False

        def load_selected_post(self, slug):
            try:
                self.slug_auto = False
                self.record = load_text_post(self.project, slug)
                self.pending_items = deepcopy(self.record["items"])
                self.primary_text_item = (
                    self.pending_items[0] if self.record["desktop_editable"] else None
                )
                self.render_item_overview()
                self.selected_slug = slug
                self.title_entry.set_text(self.record["title"])
                self.slug_entry.set_text(self.record["slug"])
                self.summary_entry.set_text(self.record["summary"])
                if self.record["desktop_editable"]:
                    self.load_text_into_buffer(self.record["items"][0])
                else:
                    self.body.get_buffer().set_text(self.record["desktop_text"])
                self.body_scroll.set_visible(self.record["desktop_editable"])
                self.published.set_active(self.record["status"] == "published")
                editable = self.record["desktop_editable"]
                self.set_post_editable(editable)
                self.slug_entry.set_editable(False)
                self.body_label.set_text(
                    "Text" if editable else "Ordered post items"
                )
                self.mark_clean()
                self.report("" if editable else "Edit, reorder, or remove items below, then save the post.")
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))

        def save_post(self, _button):
            self.save_current_post()

        def add_youtube_dialog(self, _button):
            if self.project is None:
                self.report("Open a project before adding a video")
                return
            window = Gtk.Window(
                title="Add YouTube video", transient_for=self,
                modal=True, default_width=460,
            )
            form = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=10,
                margin_top=16, margin_bottom=16,
                margin_start=16, margin_end=16,
            )
            title = self.field(form, "Video title (optional)")
            url = self.field(form, "YouTube URL or video ID")
            add = Gtk.Button(label="Add video")
            add.add_css_class("suggested-action")
            add.connect("clicked", self.add_youtube_item, window, title, url)
            form.append(add)
            window.set_child(form)
            window.present()

        def add_youtube_item(self, _button, window, title_entry, url_entry):
            try:
                video_id = extract_youtube_video_id(url_entry.get_text())
                item = {"type": "youtube", "video_id": video_id}
                title = title_entry.get_text().strip()
                if title:
                    item["title"] = title
                self.queue_item(item)
                window.close()
            except SourceError as exc:
                self.report(str(exc))

        def queue_item(self, item):
            self.pending_items.append(item)
            self.render_item_overview()
            self.mark_items_dirty()
            self.report("Item added. Save the post to keep it.")

        def add_text_item(self, _button):
            self.queue_item({"type": "text", "text": ""})

        def add_html_dialog(self, _button):
            window = Gtk.Window(
                title="Add HTML code", transient_for=self,
                modal=True, default_width=760, default_height=620,
            )
            layout = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=10,
                margin_top=16, margin_bottom=16,
                margin_start=16, margin_end=16,
            )
            layout.append(Gtk.Label(
                label="Paste or write HTML source. Folio removes unsafe elements when saving.",
                xalign=0, wrap=True,
            ))
            title_entry = self.field(layout, "Item title (optional)")
            scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
            source = Gtk.TextView(
                monospace=True, wrap_mode=Gtk.WrapMode.NONE,
                hexpand=True, vexpand=True,
            )
            source.get_buffer().set_text("<p></p>")
            scroll.set_child(source)
            layout.append(scroll)
            actions = Gtk.Box(spacing=8)
            cancel = Gtk.Button(label="Cancel")
            cancel.connect("clicked", lambda _button: window.close())
            actions.append(cancel)
            add = Gtk.Button(label="Add HTML code")
            add.add_css_class("suggested-action")
            add.connect("clicked", self.queue_html_item, window, source, title_entry)
            actions.append(add)
            layout.append(actions)
            window.set_child(layout)
            window.present()

        def queue_html_item(self, _button, window, source, title_entry):
            buffer = source.get_buffer()
            markup = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            safe_markup = sanitize_document_html(markup)
            if not html_to_plain_text(safe_markup).strip():
                self.report("HTML content must contain visible text")
                return
            item = {"type": "text", "html": markup}
            title = title_entry.get_text().strip()
            if title:
                item["title"] = title
            self.queue_item(item)
            window.close()

        def mark_items_dirty(self):
            self.clean_values = (*self.editor_values()[:-1], "pending")
            self.save_button.set_sensitive(True)

        def stop_overview_audio(self):
            for player in self.overview_audio_players:
                player.pause()
            self.overview_audio_players = []

        def render_item_overview(self):
            self.stop_overview_audio()
            while child := self.items_overview.get_first_child():
                self.items_overview.remove(child)
            if not self.pending_items:
                self.items_overview.set_visible(False)
                return
            if (self.record and self.record.get("desktop_editable")
                    and len(self.pending_items) == 1
                    and self.pending_items[0].get("type") == "text"):
                self.items_overview.set_visible(False)
                return
            self.items_overview.append(Gtk.Label(label="Post items", xalign=0))
            for index, item in enumerate(self.pending_items):
                kind = item.get("type", "unknown")
                type_label = (
                    "HTML code" if kind == "text" and item.get("html") else
                    "YouTube" if kind == "youtube" else kind.title()
                )
                title = item.get("title") or {
                    "text": "HTML code" if item.get("html") else "Text block",
                    "gallery": f"Gallery ({len(item.get('media', []))} images)",
                    "audio": Path(item.get("path") or item.get("file") or "Audio").name,
                    "document": Path(item.get("path") or item.get("file") or "Document").name,
                    "youtube": item.get("video_id") or "Video",
                }.get(kind, type_label)
                card = Gtk.Frame()
                content = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=6,
                    margin_top=10, margin_bottom=10,
                    margin_start=10, margin_end=10,
                )
                card.set_child(content)
                heading = Gtk.Box(spacing=8)
                heading.append(Gtk.Label(
                    label=f"{index + 1}. {type_label} · {title}",
                    xalign=0, hexpand=True, wrap=True,
                ))
                up = Gtk.Button(label="↑", tooltip_text="Move item up", sensitive=index > 0)
                up.connect("clicked", self.move_item, index, -1)
                heading.append(up)
                down = Gtk.Button(
                    label="↓", tooltip_text="Move item down",
                    sensitive=index < len(self.pending_items) - 1,
                )
                down.connect("clicked", self.move_item, index, 1)
                heading.append(down)
                primary_text = (
                    self.record and self.record.get("desktop_editable")
                    and item is self.primary_text_item
                )
                remove = Gtk.Button(
                    label="Remove", sensitive=len(self.pending_items) > 1 and not primary_text,
                )
                remove.connect("clicked", self.remove_item, index)
                heading.append(remove)
                content.append(heading)
                title_entry = Gtk.Entry(
                    placeholder_text="Item title (optional)",
                    text=item.get("title", ""), hexpand=True,
                )
                title_entry.connect("changed", self.item_title_changed, index)
                content.append(title_entry)
                if kind == "text":
                    if primary_text:
                        content.append(Gtk.Label(
                            label="Edit this text in the text field below.", xalign=0,
                        ))
                    else:
                        is_html = "html" in item
                        content.append(Gtk.Label(
                            label="HTML source" if is_html else "Text (Markdown)",
                            xalign=0,
                        ))
                        source = Gtk.TextView(
                            monospace=is_html,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            hexpand=True,
                        )
                        buffer = source.get_buffer()
                        buffer.set_text(item.get("html", "") if is_html else item.get("text", ""))
                        buffer.connect("changed", self.inline_text_changed, item, is_html)
                        scroller = Gtk.ScrolledWindow(hexpand=True)
                        scroller.set_size_request(-1, 170)
                        scroller.set_child(source)
                        content.append(scroller)
                if kind == "gallery":
                    gallery = Gtk.FlowBox()
                    gallery.set_selection_mode(Gtk.SelectionMode.NONE)
                    gallery.set_min_children_per_line(2)
                    gallery.set_max_children_per_line(8)
                    gallery.set_column_spacing(8)
                    gallery.set_row_spacing(8)
                    gallery.set_homogeneous(False)
                    gallery_index = 0
                    for image in item.get("media", []):
                        image_path = image.get("path")
                        if not image_path and image.get("file") and self.project:
                            image_path = str(project_media_path(self.project, image["file"]))
                        tile = Gtk.Box(
                            orientation=Gtk.Orientation.VERTICAL,
                            spacing=4, width_request=132,
                            hexpand=False, halign=Gtk.Align.START,
                        )
                        if image_path and Path(image_path).is_file():
                            picture = Gtk.Picture()
                            picture.set_size_request(120, 90)
                            picture.set_can_shrink(True)
                            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
                            picture.set_halign(Gtk.Align.CENTER)
                            if self.load_gallery_thumbnail(picture, image_path):
                                tile.append(picture)
                            else:
                                tile.append(Gtk.Label(
                                    label="Preview unavailable",
                                    width_request=120, height_request=90,
                                    wrap=True, xalign=0.5, yalign=0.5,
                                ))
                        else:
                            tile.append(Gtk.Label(
                                label="Preview unavailable",
                                width_request=120, height_request=90,
                                wrap=True, xalign=0.5, yalign=0.5,
                            ))
                        tile.append(Gtk.Label(
                            label=Path(image_path or image.get("file") or "image").name,
                            xalign=0, wrap=True,
                        ))
                        gallery.insert(tile, -1)
                        child = gallery.get_child_at_index(gallery_index)
                        child.set_halign(Gtk.Align.START)
                        gallery_index += 1
                    content.append(gallery)
                elif kind in {"audio", "document"}:
                    path = self.item_local_path(item)
                    content.append(Gtk.Label(
                        label=Path(path).name if path else "Missing file",
                        xalign=0, wrap=True,
                    ))
                    if kind == "audio" and path and Path(path).is_file():
                        player = Gtk.MediaFile.new_for_file(Gio.File.new_for_path(path))
                        controls = Gtk.MediaControls.new(player)
                        controls.set_hexpand(True)
                        content.append(controls)
                        self.overview_audio_players.append(player)
                    if kind == "document":
                        description = Gtk.Entry(
                            placeholder_text="Document description (optional)",
                            text=item.get("description", ""), hexpand=True,
                        )
                        description.connect("changed", self.document_description_changed, index)
                        content.append(description)
                        open_button = Gtk.Button(label="Open document")
                        open_button.set_sensitive(bool(path and Path(path).is_file()))
                        open_button.connect("clicked", self.open_item_file, path)
                        content.append(open_button)
                elif kind == "youtube":
                    content.append(Gtk.Label(label=item.get("video_id", ""), xalign=0))
                    actions = Gtk.Box(spacing=8)
                    open_button = Gtk.Button(label="Watch video")
                    open_button.connect("clicked", self.open_youtube, item.get("video_id", ""))
                    actions.append(open_button)
                    edit = Gtk.Button(label="Edit video…")
                    edit.connect("clicked", self.edit_youtube_item, index)
                    actions.append(edit)
                    content.append(actions)
                self.items_overview.append(card)
            self.items_overview.set_visible(True)

        @staticmethod
        def load_gallery_thumbnail(picture, image_path):
            try:
                from PIL import Image, ImageOps
                with Image.open(image_path) as source:
                    image = ImageOps.exif_transpose(source)
                    image.thumbnail((240, 160), Image.Resampling.LANCZOS)
                    output = BytesIO()
                    image.save(output, format="PNG")
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(output.getvalue()))
                picture.set_paintable(texture)
                return True
            except (OSError, ValueError, SourceError):
                return False

        def inline_text_changed(self, buffer, item, is_html):
            if not any(current is item for current in self.pending_items):
                return
            value = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            item["html" if is_html else "text"] = value
            self.mark_items_dirty()

        def edit_youtube_item(self, _button, item_index):
            if item_index >= len(self.pending_items):
                return
            item = self.pending_items[item_index]
            window = Gtk.Window(
                title="Edit YouTube item", transient_for=self,
                modal=True, default_width=520,
            )
            layout = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=10,
                margin_top=16, margin_bottom=16,
                margin_start=16, margin_end=16,
            )
            title = self.field(layout, "Video title (optional)")
            title.set_text(item.get("title", ""))
            url = self.field(layout, "YouTube URL or video ID")
            url.set_text(item.get("video_id", ""))
            save = Gtk.Button(label="Save video")
            save.add_css_class("suggested-action")
            save.connect("clicked", self.save_youtube_item, window, item_index, title, url)
            layout.append(save)
            window.set_child(layout)
            window.present()

        def save_youtube_item(self, _button, window, item_index, title_entry, url_entry):
            try:
                item = self.pending_items[item_index]
                item["video_id"] = extract_youtube_video_id(url_entry.get_text())
                title = title_entry.get_text().strip()
                if title:
                    item["title"] = title
                else:
                    item.pop("title", None)
                self.mark_items_dirty()
                self.render_item_overview()
                window.close()
            except (IndexError, SourceError) as exc:
                self.report(str(exc))

        def item_local_path(self, item):
            if item.get("path"):
                return item["path"]
            if item.get("file") and self.project:
                return str(project_media_path(self.project, item["file"]))
            return None

        def open_item_file(self, _button, path):
            if path and Path(path).is_file():
                Gio.AppInfo.launch_default_for_uri(Path(path).as_uri(), None)

        def open_youtube(self, _button, video_id):
            Gio.AppInfo.launch_default_for_uri(
                f"https://www.youtube.com/watch?v={video_id}", None
            )

        def item_title_changed(self, entry, index):
            if index >= len(self.pending_items):
                return
            value = entry.get_text().strip()
            if value:
                self.pending_items[index]["title"] = value
            else:
                self.pending_items[index].pop("title", None)
            self.mark_items_dirty()

        def document_description_changed(self, entry, index):
            if index >= len(self.pending_items):
                return
            value = entry.get_text().strip()
            if value:
                self.pending_items[index]["description"] = value
            else:
                self.pending_items[index].pop("description", None)
            self.mark_items_dirty()

        def move_item(self, _button, index, direction):
            destination = index + direction
            if destination < 0 or destination >= len(self.pending_items):
                return
            self.pending_items[index], self.pending_items[destination] = (
                self.pending_items[destination], self.pending_items[index]
            )
            self.mark_items_dirty()
            self.render_item_overview()

        def remove_item(self, _button, index):
            if len(self.pending_items) <= 1:
                self.report("A post must contain at least one item")
                return
            del self.pending_items[index]
            self.mark_items_dirty()
            self.render_item_overview()

        def choose_gallery(self, _button):
            dialog = Gtk.FileDialog(title="Choose gallery images")
            file_filter = Gtk.FileFilter(name="Supported images")
            for suffix in (
                "jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff",
                "heic", "heif", "avif", "mpo", "dng",
            ):
                file_filter.add_suffix(suffix)
            dialog.set_default_filter(file_filter)
            dialog.open_multiple(self, None, self.gallery_chosen)

        def gallery_chosen(self, dialog, result):
            try:
                files = dialog.open_multiple_finish(result)
            except GLib.Error:
                return
            paths = [files.get_item(index).get_path() for index in range(files.get_n_items())]
            paths = [path for path in paths if path]
            if paths:
                self.queue_media_paths(paths, "gallery")

        def choose_audio(self, _button):
            self.choose_media_file("Choose an MP3 audio file", "mp3", "audio")

        def choose_document(self, _button):
            self.choose_media_file("Choose a document", ("pdf", "html", "txt"), "document")

        def choose_media_file(self, title, suffixes, kind):
            dialog = Gtk.FileDialog(title=title)
            file_filter = Gtk.FileFilter(name=title)
            for suffix in (suffixes if isinstance(suffixes, tuple) else (suffixes,)):
                file_filter.add_suffix(suffix)
            dialog.set_default_filter(file_filter)
            dialog.open(self, None, lambda picker, result: self.media_file_chosen(picker, result, kind))

        def media_file_chosen(self, dialog, result, kind):
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return
            path = file.get_path()
            if path:
                self.queue_media_paths([path], kind)

        @staticmethod
        def format_bytes(size):
            if size >= 1024 * 1024:
                return f"{size / (1024 * 1024):.1f} MiB"
            return f"{size / 1024:.0f} KiB"

        def queue_media_paths(self, paths, kind):
            image_extensions = {
                ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif",
                ".tiff", ".heic", ".heif", ".avif", ".mpo", ".dng",
            }
            extensions = image_extensions if kind == "gallery" else (
                {".mp3"} if kind == "audio" else {".pdf", ".html", ".txt"}
            )
            limit = MAX_IMAGE_IMPORT_BYTES if kind == "gallery" else MAX_DEPLOYED_FILE_BYTES
            accepted = []
            rejected = []
            total_bytes = 0
            for raw_path in paths:
                path = Path(raw_path)
                try:
                    size = path.stat().st_size
                except OSError as exc:
                    rejected.append(f"{path.name}: {exc}")
                    continue
                if not path.is_file():
                    rejected.append(f"{path.name}: not a regular file")
                elif path.suffix.lower() not in extensions:
                    rejected.append(f"{path.name}: unsupported {kind} format")
                elif size > limit:
                    rejected.append(
                        f"{path.name}: {self.format_bytes(size)} exceeds "
                        f"the {self.format_bytes(limit)} import limit"
                    )
                else:
                    accepted_path = path
                    if kind == "gallery" and path.suffix.lower() in {".heic", ".heif"}:
                        self.report(f"Converting {path.name} for the site…")
                        destination = Path(self.import_tempdir.name) / str(self.import_index)
                        self.import_index += 1
                        try:
                            accepted_path = normalize_image(path, destination)
                        except SourceError as exc:
                            rejected.append(str(exc))
                            continue
                    accepted.append(str(accepted_path))
                    total_bytes += accepted_path.stat().st_size
            if accepted:
                if kind == "gallery":
                    self.queue_item({
                        "type": "gallery",
                        "media": [{"path": path} for path in accepted],
                    })
                else:
                    self.queue_item({"type": kind, "path": accepted[0]})
            if rejected:
                summary = "; ".join(rejected[:3])
                if len(rejected) > 3:
                    summary += f"; and {len(rejected) - 3} more"
                self.report(f"Queued {len(accepted)} {kind} file(s), {len(rejected)} skipped: {summary}")
            elif accepted:
                suffix = (
                    "; images over 25 MiB will be converted during save"
                    if kind == "gallery" and total_bytes > MAX_DEPLOYED_FILE_BYTES else ""
                )
                self.report(
                    f"Queued {len(accepted)} {kind} file(s), "
                    f"{self.format_bytes(total_bytes)} total{suffix}"
                )

        def show_history(self, _button):
            if self.project is None or self.record is None:
                return
            try:
                revisions = post_history(self.project, self.record["slug"])
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))
                return
            if not revisions:
                self.report("No saved revisions for this post")
                return
            window = Gtk.Window(
                title=f"History · {self.record['title']}",
                transient_for=self,
                modal=True,
                default_width=520,
                default_height=420,
            )
            rows = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=8,
                margin_top=16, margin_bottom=16,
                margin_start=16, margin_end=16,
            )
            rows.append(Gtk.Label(label="Choose a saved revision to restore", xalign=0))
            scroll = Gtk.ScrolledWindow(vexpand=True)
            scroll.set_child(rows)
            window.set_child(scroll)
            for revision in revisions:
                row = Gtk.Box(spacing=8)
                label = Gtk.Label(
                    label=f"{revision['created_at']} · {revision['title']}",
                    xalign=0, hexpand=True,
                )
                row.append(label)
                restore = Gtk.Button(label="Restore")
                restore.connect(
                    "clicked", self.confirm_restore,
                    window, revision["revision"], self.record["slug"],
                )
                row.append(restore)
                rows.append(row)
            window.present()

        def confirm_restore(self, _button, history_window, revision, slug):
            dialog = Gtk.AlertDialog(
                message="Restore this revision?",
                detail="Folio will save the current post as a revision before restoring.",
            )
            dialog.set_buttons(["Cancel", "Restore"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            dialog.choose(
                self, None,
                lambda alert, result: self.restore_choice(
                    alert, result, history_window, revision, slug,
                ),
            )

        def restore_choice(self, dialog, result, history_window, revision, slug):
            try:
                choice = dialog.choose_finish(result)
                if choice != 1:
                    return
                restore_post(self.project, slug, revision)
                history_window.close()
                self.refresh_posts()
                self.load_selected_post(slug)
                self.report("Revision restored")
            except (OSError, SourceError, ValueError, GLib.Error) as exc:
                self.report(str(exc))

        def save_current_post(self):
            if self.build_in_progress:
                self.report("Wait for the site build to finish before saving")
                return False
            if self.project is None:
                self.report("Open a site project before saving")
                return False
            buffer = self.body.get_buffer()
            text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            try:
                title = self.title_entry.get_text().strip()
                summary = self.summary_entry.get_text().strip()
                if self.record is not None and (
                    not self.record["desktop_editable"]
                    or self.pending_items != self.record["items"]
                ):
                    items = deepcopy(self.pending_items)
                    if self.record["desktop_editable"]:
                        primary_index = next(
                            (index for index, item in enumerate(self.pending_items)
                             if item is self.primary_text_item), None,
                        )
                        if primary_index is None:
                            raise SourceError("The primary text item is missing; reload the post")
                        primary = self.primary_text_value(text)
                        if items[primary_index].get("title"):
                            primary["title"] = items[primary_index]["title"]
                        items[primary_index] = primary
                    save_post_metadata(
                        self.project, title=title, summary=summary,
                        published=self.published.get_active(), existing=self.record,
                        items=items,
                    )
                elif self.record is None and self.pending_items:
                    items = deepcopy(self.pending_items)
                    if text.strip():
                        items.insert(0, self.primary_text_value(text))
                    create_post_items(
                        self.project,
                        slug=self.slug_entry.get_text().strip(),
                        title=title,
                        summary=summary,
                        published=self.published.get_active(),
                        items=items,
                    )
                else:
                    primary = self.primary_text_value(text)
                    common = dict(
                        slug=self.slug_entry.get_text().strip(),
                        title=title, summary=summary,
                        published=self.published.get_active(), existing=self.record,
                    )
                    if "html" in primary:
                        save_rich_text_post(self.project, html=primary["html"], **common)
                    else:
                        save_text_post(self.project, text=primary["text"], **common)
                slug = self.slug_entry.get_text().strip()
                self.refresh_posts()
                self.record = load_text_post(self.project, slug)
                self.pending_items = deepcopy(self.record["items"])
                self.primary_text_item = (
                    self.pending_items[0] if self.record["desktop_editable"] else None
                )
                self.render_item_overview()
                editable = self.record["desktop_editable"]
                if editable:
                    self.load_text_into_buffer(self.record["items"][0])
                else:
                    self.body.get_buffer().set_text(self.record["desktop_text"])
                self.body_scroll.set_visible(editable)
                self.set_post_editable(editable)
                self.body_label.set_text("Text" if editable else "Ordered post items")
                self.slug_entry.set_editable(False)
                self.slug_auto = False
                self.mark_clean()
                self.report("Saved")
                return True
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))
                return False

        def build_site(self, _button):
            self.start_site_build(open_preview=False)

        def open_preview(self, _button):
            self.start_site_build(open_preview=True)

        def start_site_build(self, open_preview):
            if self.project is None or self.build_in_progress or self.deployment_in_progress:
                return
            project_path = self.project
            self.build_in_progress = True
            self.build_save_was_sensitive = self.save_button.get_sensitive()
            self.build_request += 1
            request_id = self.build_request
            for button in (self.build_button, self.preview_button, self.deploy_button, self.save_button):
                button.set_sensitive(False)
            self.history_button.set_sensitive(False)
            self.settings_button.set_sensitive(False)
            self.report(
                "Building the last saved site; save current edits after this build"
                if self.is_dirty() else "Building published site…"
            )
            threading.Thread(
                target=self.build_worker,
                args=(project_path, request_id, open_preview),
                daemon=True,
            ).start()

        def build_worker(self, project_path, request_id, open_preview):
            try:
                destination = build_published(project_path)
                error = None
            except (OSError, SourceError, ValueError) as exc:
                destination, error = None, str(exc)
            GLib.idle_add(
                self.build_finished, project_path, request_id, open_preview,
                destination, error,
            )

        def build_finished(self, project_path, request_id, open_preview, destination, error):
            if request_id != self.build_request:
                return GLib.SOURCE_REMOVE
            self.build_in_progress = False
            self.build_button.set_sensitive(self.project is not None)
            self.preview_button.set_sensitive(self.project is not None)
            self.settings_button.set_sensitive(self.project is not None)
            self.history_button.set_sensitive(self.record is not None)
            try:
                target = deployment_target(self.project) if self.project else None
            except SourceError:
                target = None
            self.deploy_button.set_sensitive(target is not None and not self.deployment_in_progress)
            self.save_button.set_sensitive(self.build_save_was_sensitive)
            if self.project != project_path:
                return GLib.SOURCE_REMOVE
            if error:
                self.report(f"Build failed: {error}")
                return GLib.SOURCE_REMOVE
            if not open_preview:
                self.report(f"Built {destination}")
                return GLib.SOURCE_REMOVE
            try:
                directory = destination.parent.resolve()
                if self.preview_server is None or self.preview_directory != directory:
                    self.stop_preview_server()
                    self.preview_server = LocalPreviewServer(directory)
                    self.preview_directory = directory
                url = self.preview_server.base_url + destination.name
                Gio.AppInfo.launch_default_for_uri(url, None)
                self.report(f"Opened local preview at {url}")
            except (OSError, SourceError, ValueError) as exc:
                self.report(f"Site built, but preview could not open: {exc}")
            return GLib.SOURCE_REMOVE

        def stop_preview_server(self):
            if self.preview_server is not None:
                self.preview_server.close()
                self.preview_server = None
                self.preview_directory = None

        def confirm_deploy(self, _button):
            if self.project is None or self.deployment_in_progress or self.build_in_progress:
                return
            try:
                target = deployment_target(self.project)
            except (OSError, SourceError, ValueError) as exc:
                self.report(str(exc))
                return
            if target is None:
                self.report("Configure a Cloudflare Pages project before deploying")
                return
            name, branch = target
            dialog = Gtk.AlertDialog(
                message="Deploy to Cloudflare Pages?",
                detail=f"Folio will build the published site and upload it to {name} on {branch}. Drafts are excluded.",
            )
            dialog.set_buttons(["Cancel", "Deploy"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            project_path = self.project
            dialog.choose(self, None, lambda alert, result: self.deploy_choice(alert, result, project_path))

        def deploy_choice(self, dialog, result, project_path):
            try:
                choice = dialog.choose_finish(result)
            except GLib.Error:
                return
            if choice != 1 or self.project != project_path or self.deployment_in_progress:
                return
            self.deployment_in_progress = True
            self.deploy_button.set_sensitive(False)
            self.report(f"Deploying {project_path.name}…")
            threading.Thread(target=self.deploy_worker, args=(project_path,), daemon=True).start()

        def deploy_worker(self, project_path):
            try:
                result = deploy_published(project_path)
                error = None
            except (OSError, SourceError, ValueError) as exc:
                result, error = "", str(exc)
            GLib.idle_add(self.deploy_finished, project_path, result, error)

        def deploy_finished(self, project_path, result, error):
            self.deployment_in_progress = False
            if self.project == project_path:
                try:
                    target = deployment_target(project_path)
                except SourceError:
                    target = None
                self.deploy_button.set_sensitive(target is not None)
                self.report(error or f"Deployment complete. {result[-600:]}")
            return False

    class FolioApplication(Adw.Application):
        def __init__(self):
            super().__init__(application_id="io.github.xyzypsyn.Folio")

        def do_activate(self):
            window = self.props.active_window
            if window is None:
                window = FolioWindow(self)
            window.present()

    return FolioApplication().run([])
