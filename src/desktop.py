"""GTK application shell for Folio's local browser editor."""

import json
import os
import signal
import tempfile
import threading
from pathlib import Path

from .config import load_config
from .frontmatter import SourceError
from .webapp import AuthoringServer, build_published_site
from .workspaces import (
    initialize_author_project,
    load_workspace_state,
    remember_workspace,
    select_author_project,
    validate_author_project,
    workspace_state_path,
)


def _desktop_state_path() -> Path:
    return workspace_state_path().with_name("desktop-window.json")


def _load_window_state() -> dict[str, int | bool]:
    try:
        state = json.loads(_desktop_state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"width": 1280, "height": 820, "maximized": False}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {"width": 1280, "height": 820, "maximized": False}
    if not isinstance(state, dict):
        return {"width": 1280, "height": 820, "maximized": False}
    width = state.get("width", 1280)
    height = state.get("height", 820)
    maximized = state.get("maximized", False)
    if type(width) is not int or not 720 <= width <= 8192:
        width = 1280
    if type(height) is not int or not 540 <= height <= 8192:
        height = 820
    return {"width": width, "height": height, "maximized": bool(maximized)}


def _save_window_state(width: int, height: int, maximized: bool) -> None:
    path = _desktop_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump({"width": width, "height": height, "maximized": maximized}, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _project_write_error(project: Path) -> str | None:
    if not os.access(project, os.W_OK):
        return f"The project folder is read-only: {project}"
    config_path = project / "config.toml"
    if not os.access(config_path, os.W_OK):
        return f"The project settings are read-only: {config_path}"
    try:
        config = load_config(project)
    except (OSError, ValueError, SourceError) as exc:
        return f"Could not read project settings: {exc}"
    paths = config.get("paths", {})
    writable_paths = (
        project / paths.get("posts", "content/posts"),
        project / paths.get("media", "content/media"),
        project / paths.get("media_manifest", "content/media/manifest.json"),
    )
    for path in writable_paths:
        if not os.access(path, os.W_OK):
            return f"A project folder needed for editing is read-only: {path}"
    return None


def resolve_desktop_project(
    project_dir: Path | None = None,
    *,
    cwd: Path | None = None,
    state_file: Path | None = None,
) -> Path:
    """Resolve and remember a project through the shared workspace rules."""
    return select_author_project(
        project_dir=project_dir,
        state_file=state_file,
        cwd=cwd,
        interactive=False,
    )


def start_authoring_server(project: Path) -> AuthoringServer:
    """Start the shell's loopback server, closing its socket on startup error."""
    server = AuthoringServer(project)
    try:
        server.start()
    except Exception:
        try:
            server.stop()
        except Exception:
            pass
        raise
    return server


def _desktop_build_result(
    project: Path,
) -> tuple[tuple[int, int, Path] | None, str | None]:
    """Return a build result or an error string for the GTK callback."""
    try:
        return build_published_site(project), None
    except Exception as exc:
        return None, str(exc).strip() or type(exc).__name__


class _DownloadSessionBinding:
    """Keep one download-started listener for the active WebView."""

    def __init__(self) -> None:
        self.session = None
        self.handler_id = None

    def bind(self, session, callback) -> None:
        self.release()
        self.session = session
        self.handler_id = session.connect("download-started", callback)

    def release(self) -> None:
        if self.session is not None and self.handler_id is not None:
            self.session.disconnect(self.handler_id)
        self.session = None
        self.handler_id = None


def run_desktop(project: Path | None = None) -> int:
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Adw, Gio, GLib, Gtk, WebKit
    except (ImportError, ValueError) as exc:
        raise SourceError(
            "The Folio desktop shell needs GTK 4, libadwaita, and WebKitGTK 6"
        ) from exc

    class FolioApplication(Adw.Application):
        def __init__(self):
            super().__init__(application_id="org.folio.Folio")
            self.window = None
            self.project = None
            self.server = None
            self.webview = None
            self.download_binding = _DownloadSessionBinding()
            self.download_toasts = {}
            self.build_in_progress = False
            self.close_allowed = False
            self.close_check_pending = False
            self.state_save_source = 0
            self.window_state = _load_window_state()

        def do_activate(self):
            if self.window is not None:
                self.window.present()
                return

            Gtk.Window.set_default_icon_name("folio")
            self.window = Adw.ApplicationWindow(
                application=self,
                title="Folio",
                default_width=self.window_state["width"],
                default_height=self.window_state["height"],
            )
            self.window.connect("close-request", self.close_requested)
            self.window.connect("notify::width", self.schedule_window_state_save)
            self.window.connect("notify::height", self.schedule_window_state_save)

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.toast_overlay = Adw.ToastOverlay()
            self.toast_overlay.set_child(root)
            self.window.set_content(self.toast_overlay)
            self.header = Adw.HeaderBar()
            self.header.set_title_widget(Gtk.Label(label="Folio"))
            root.append(self.header)

            self.project_name_label = Gtk.Label(label="Choose a project", xalign=0)
            self.project_name_label.set_hexpand(True)
            self.header.pack_start(self.project_name_label)
            self.open_button = Gtk.Button(label="Projects…")
            self.open_button.connect("clicked", self.show_project_picker)
            self.header.pack_start(self.open_button)
            self.folder_button = Gtk.Button(label="Open folder in file manager")
            self.folder_button.set_sensitive(False)
            self.folder_button.connect("clicked", self.open_project_folder)
            self.header.pack_end(self.folder_button)
            self.build_button = Gtk.Button(label="Build published site")
            self.build_button.add_css_class("suggested-action")
            self.build_button.set_sensitive(False)
            self.build_button.connect("clicked", self.build_site)
            self.header.pack_end(self.build_button)

            self.content = Gtk.Stack(hexpand=True, vexpand=True)
            root.append(self.content)
            self.build_project_picker()
            self.build_loading_page()
            self.content.set_visible_child_name("project-picker")
            self.window.present()

            if self.window_state["maximized"]:
                self.window.maximize()
            self.resolve_starting_project()

        def build_project_picker(self):
            page = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=12,
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
                width_request=540,
                margin_top=32,
                margin_bottom=32,
                margin_start=32,
                margin_end=32,
            )
            page.append(Gtk.Label(
                label="Open or create a Folio site project",
                xalign=0,
                css_classes=["title-2"],
            ))
            row = Gtk.Box(spacing=8)
            self.project_entry = Gtk.Entry(
                placeholder_text="Path to a site project folder",
                hexpand=True,
            )
            row.append(self.project_entry)
            choose = Gtk.Button(label="Choose…")
            choose.connect("clicked", self.choose_project)
            row.append(choose)
            page.append(row)

            actions = Gtk.Box(spacing=8)
            open_button = Gtk.Button(label="Open project")
            open_button.add_css_class("suggested-action")
            open_button.connect("clicked", self.open_project_from_entry)
            actions.append(open_button)
            create_button = Gtk.Button(label="Create site here")
            create_button.connect("clicked", self.create_project_from_entry)
            actions.append(create_button)
            page.append(actions)

            navigation = Gtk.Box(spacing=8)
            self.return_to_project_button = Gtk.Button(
                label="Return to current project",
            )
            self.return_to_project_button.set_visible(False)
            self.return_to_project_button.connect(
                "clicked", self.return_to_current_project,
            )
            navigation.append(self.return_to_project_button)
            self.pages_setup_button = Gtk.Button(
                label="Cloudflare Pages settings…",
            )
            self.pages_setup_button.set_visible(False)
            self.pages_setup_button.set_tooltip_text(
                "Create or select a Pages project for the current Folio site"
            )
            self.pages_setup_button.connect("clicked", self.open_pages_settings)
            navigation.append(self.pages_setup_button)
            page.append(navigation)

            self.project_status = Gtk.Label(xalign=0, wrap=True)
            page.append(self.project_status)
            self.recent_projects_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=6,
            )
            page.append(self.recent_projects_box)

            self.content.add_named(page, "project-picker")
            self.refresh_project_picker_recents()

        def refresh_project_picker_recents(self):
            while child := self.recent_projects_box.get_first_child():
                self.recent_projects_box.remove(child)
            try:
                recent = load_workspace_state().get("recent_projects", [])
            except SourceError as exc:
                self.project_status.set_text(str(exc))
                recent = []
            self.recent_projects_box.append(Gtk.Label(
                label="Recent projects",
                xalign=0,
            ))
            if not recent:
                self.recent_projects_box.append(Gtk.Label(
                    label="No recent projects",
                    xalign=0,
                ))
                return
            for recent_path in recent:
                path = Path(recent_path)
                button = Gtk.Button(
                    label=path.name or str(path),
                    tooltip_text=str(path),
                    halign=Gtk.Align.FILL,
                )
                button.connect("clicked", self.open_project_path, path)
                self.recent_projects_box.append(button)

        def show_project_picker(self, _button=None):
            has_project = self.project is not None
            self.return_to_project_button.set_visible(has_project)
            self.pages_setup_button.set_visible(has_project)
            self.refresh_project_picker_recents()
            self.content.set_visible_child_name("project-picker")

        def return_to_current_project(self, _button):
            self.show_editor_or_project_picker()

        def open_pages_settings(self, _button):
            if self.project is None or self.webview is None or self.server is None:
                return
            self.webview.evaluate_javascript(
                "Boolean(window.__folioHasUnsavedStreamPosts)",
                -1,
                None,
                None,
                None,
                self.pages_settings_dirty_check,
            )

        def pages_settings_dirty_check(self, webview, result):
            try:
                has_unsaved = webview.evaluate_javascript_finish(result).to_boolean()
            except GLib.Error as exc:
                self.show_error("Could not check for unsaved changes", str(exc))
                return
            if not has_unsaved:
                self.load_pages_settings()
                return
            dialog = Gtk.AlertDialog(
                message="Discard unsaved post changes and open site settings?",
                detail="The unsaved changes in the current Posts workspace will be lost.",
            )
            dialog.set_buttons(["Keep editing", "Discard and open settings"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            dialog.choose(self.window, None, self.pages_settings_choice)

        def pages_settings_choice(self, dialog, result):
            try:
                if dialog.choose_finish(result) == 1:
                    self.load_pages_settings()
            except GLib.Error:
                return

        def load_pages_settings(self):
            if self.project is None or self.webview is None or self.server is None:
                return
            self.webview.load_uri(f"{self.server.url.rstrip('/')}/settings?desktop=1")
            self.show_editor_or_project_picker()

        def build_loading_page(self):
            page = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=12,
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
            )
            spinner = Gtk.Spinner(spinning=True)
            page.append(spinner)
            self.loading_label = Gtk.Label(label="Starting Folio editor…")
            page.append(self.loading_label)
            self.content.add_named(page, "loading")

        def resolve_starting_project(self):
            try:
                state = load_workspace_state()
            except SourceError as exc:
                self.project_status.set_text(str(exc))
                self.show_error("Could not read recent projects", str(exc))
                return
            last_project = state.get("last_project")
            if last_project and not Path(last_project).is_dir():
                self.show_error(
                    "Recent project folder is missing",
                    f"Folio could not find {last_project}. Choose another project folder.",
                )
            try:
                selected = resolve_desktop_project(project)
            except (OSError, SourceError, ValueError) as exc:
                self.project_status.set_text(str(exc))
                self.content.set_visible_child_name("project-picker")
                if project is not None or "last_project" in str(exc):
                    self.show_error("Could not open the recent project", str(exc))
                return
            self.open_selected_project(selected)

        def choose_project(self, _button):
            dialog = Gtk.FileDialog(title="Choose a site folder")
            dialog.select_folder(
                self.window, None,
                lambda picker, result: self.project_folder_chosen(picker, result),
            )

        def project_folder_chosen(self, dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if folder and folder.get_path():
                self.project_entry.set_text(folder.get_path())
                self.project_status.set_text(
                    "Folder selected. Open an existing Folio site, or create "
                    "a new site in an empty folder."
                )

        def open_project_from_entry(self, _button):
            value = self.project_entry.get_text().strip()
            if not value:
                self.project_status.set_text("Choose a project folder first.")
                return
            self.open_project_path(None, Path(value).expanduser())

        def create_project_from_entry(self, _button):
            value = self.project_entry.get_text().strip()
            if not value:
                self.project_status.set_text("Choose an empty folder first.")
                return
            try:
                selected = initialize_author_project(Path(value).expanduser())
            except (OSError, SourceError, ValueError) as exc:
                self.project_status.set_text(str(exc))
                self.show_error("Could not create the site", str(exc))
                return
            self.open_selected_project(selected)

        def open_project_path(self, _button, path):
            if path.is_dir() and not (path / "config.toml").exists():
                self.project_entry.set_text(str(path))
                self.project_status.set_text(
                    "This folder is not a Folio site. If it is empty, choose "
                    "Create site here."
                )
                return
            try:
                selected = validate_author_project(path)
            except (OSError, SourceError, ValueError) as exc:
                self.project_status.set_text(str(exc))
                self.show_error("Could not open the project", str(exc))
                return
            self.open_selected_project(selected)

        def open_selected_project(self, selected):
            selected = selected.expanduser().resolve()
            write_error = _project_write_error(selected)
            if write_error:
                self.project_status.set_text(write_error)
                if self.project is None:
                    self.content.set_visible_child_name("project-picker")
                self.show_error("Project is not writable", write_error)
                return
            if self.project is not None and selected == self.project:
                self.show_editor_or_project_picker()
                return
            if self.project is not None and selected != self.project:
                if self.webview is None:
                    self.confirm_project_switch(selected)
                    return
                self.webview.evaluate_javascript(
                    "Boolean(window.__folioHasUnsavedStreamPosts)",
                    -1,
                    None,
                    None,
                    None,
                    self.project_switch_dirty_check,
                    selected,
                )
                return
            self.load_editor(selected)

        def confirm_project_switch(self, selected, *, discard_unsaved=False):
            if discard_unsaved:
                dialog = Gtk.AlertDialog(
                    message="Discard unsaved post changes and switch project?",
                    detail="The unsaved changes in the current Posts workspace will be lost.",
                )
                dialog.set_buttons(["Keep editing", "Discard and open project"])
            else:
                dialog = Gtk.AlertDialog(
                    message="Open another project?",
                    detail="The current editor window will be replaced.",
                )
                dialog.set_buttons(["Cancel", "Open project"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            dialog.choose(
                self.window, None,
                lambda alert, result: self.switch_project_choice(alert, result, selected),
            )

        def project_switch_dirty_check(self, webview, result, selected):
            try:
                has_unsaved = webview.evaluate_javascript_finish(result).to_boolean()
            except GLib.Error as exc:
                self.show_error("Could not check for unsaved changes", str(exc))
                return
            self.confirm_project_switch(selected, discard_unsaved=has_unsaved)

        def switch_project_choice(self, dialog, result, selected):
            try:
                if dialog.choose_finish(result) == 1:
                    self.load_editor(selected)
            except GLib.Error:
                return

        def load_editor(self, selected):
            selected = selected.expanduser().resolve()
            try:
                next_server = start_authoring_server(selected)
            except (OSError, RuntimeError, SourceError, ValueError) as exc:
                message = str(exc)
                self.project_status.set_text(message)
                self.show_error("Could not start the local editor", message)
                if self.project is None:
                    self.window.set_title("Folio")
                    self.project_name_label.set_text("Choose a project")
                    self.folder_button.set_sensitive(False)
                    self.build_button.set_sensitive(False)
                    self.content.set_visible_child_name("project-picker")
                return
            try:
                remember_workspace(selected)
            except (OSError, SourceError, ValueError) as exc:
                next_server.stop()
                message = f"Could not remember the project: {exc}"
                self.project_status.set_text(message)
                self.show_error("Could not open the project", message)
                if self.project is None:
                    self.content.set_visible_child_name("project-picker")
                return

            previous_server = self.server
            self.retire_webview()
            self.server = next_server
            self.project = selected
            self.project_status.set_text("")
            self.window.set_title(f"Folio — {selected.name or selected}")
            self.project_name_label.set_text(selected.name or str(selected))
            self.folder_button.set_sensitive(True)
            self.build_button.set_sensitive(False)
            self.content.set_visible_child_name("loading")
            if previous_server is not None:
                previous_server.stop()

            self.webview = WebKit.WebView(hexpand=True, vexpand=True)
            # GTK's WebKitWebView is not focusable by default. Keep the
            # embedded document in the GTK focus chain so keyboard and Orca
            # users can reach its browser-editor controls from the shell.
            self.webview.set_focusable(True)
            self.webview.connect("decide-policy", self.decide_navigation)
            self.webview.connect("load-changed", self.editor_load_changed)
            self.webview.connect("load-failed", self.editor_load_failed)
            self.download_binding.bind(
                self.webview.get_network_session(), self.download_started,
            )
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.append(self.webview)
            page_name = f"editor-{id(self.webview)}"
            self.content.add_named(page, page_name)
            # This query flag is the editor's explicit GTK/WebKit presentation
            # context. Browser users continue to get the normal web layout.
            self.webview.load_uri(f"{self.server.url.rstrip('/')}/posts?desktop=1")

        def retire_webview(self):
            self.download_binding.release()
            previous = self.webview
            self.webview = None
            if previous is None:
                return
            previous.stop_loading()
            page = previous.get_parent()
            if page is not None and page.get_parent() is self.content:
                self.content.remove(page)

        def editor_load_changed(self, webview, load_event):
            if webview is not self.webview:
                return
            if load_event == WebKit.LoadEvent.FINISHED:
                self.content.set_visible_child(self.webview.get_parent())
                self.build_button.set_sensitive(True)

        def editor_load_failed(self, webview, _event, uri, error):
            if webview is not self.webview:
                return True
            if error.matches(WebKit.network_error_quark(), WebKit.NetworkError.CANCELLED):
                return True
            self.stop_server()
            self.retire_webview()
            self.project = None
            self.window.set_title("Folio")
            self.project_name_label.set_text("Choose a project")
            self.folder_button.set_sensitive(False)
            self.build_button.set_sensitive(False)
            self.content.set_visible_child_name("project-picker")
            message = f"Could not load {uri}: {error.message}"
            self.project_status.set_text(message)
            self.show_error("The local editor did not load", message)
            return True

        def download_started(self, _session, download):
            download.connect("decide-destination", self.download_destination)
            download.connect("failed", self.download_failed)
            download.connect("finished", self.download_finished)

        def download_destination(self, download, suggested_filename):
            downloads_dir = GLib.get_user_special_dir(
                GLib.UserDirectory.DIRECTORY_DOWNLOAD,
            )
            directory = Path(downloads_dir) if downloads_dir else Path.home() / "Downloads"
            try:
                directory.mkdir(parents=True, exist_ok=True)
                filename = Path(suggested_filename or "download").name or "download"
                destination = directory / filename
                suffix = destination.suffix
                stem = destination.stem
                counter = 1
                while destination.exists():
                    destination = directory / f"{stem} ({counter}){suffix}"
                    counter += 1
                download.set_destination(str(destination))
                self.project_status.set_text(f"Downloading to {destination}")
                toast = self.show_toast(f"Downloading {filename}…")
                self.download_toasts[id(download)] = toast
                toast.connect(
                    "dismissed", self.download_toast_dismissed, id(download),
                )
            except OSError as exc:
                download.cancel()
                self.show_error("Could not save download", str(exc))
            return True

        def download_failed(self, _download, error):
            if "cancel" not in error.message.lower():
                self.project_status.set_text(f"Download failed: {error.message}")
                self.finish_download_toast(
                    _download, f"Download failed: {error.message}",
                )

        def download_finished(self, download):
            destination = download.get_destination()
            if destination and Path(destination).is_file():
                filename = Path(destination).name
                self.project_status.set_text(f"Downloaded {filename}")
                self.finish_download_toast(download, f"Downloaded {filename}")

        def finish_download_toast(self, download, message):
            toast = self.download_toasts.pop(id(download), None)
            if toast is None:
                self.show_toast(message)
                return
            toast.set_title(message)
            toast.set_timeout(5)

        def download_toast_dismissed(self, toast, download_id):
            if self.download_toasts.get(download_id) is toast:
                self.download_toasts.pop(download_id, None)

        def show_toast(self, message):
            toast = Adw.Toast.new(message)
            self.toast_overlay.add_toast(toast)
            return toast

        @staticmethod
        def decide_navigation(_webview, decision, decision_type):
            if decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
                action = decision.get_navigation_action()
                uri = action.get_request().get_uri()
                if action.is_user_gesture() and uri.startswith(
                    ("http://", "https://", "mailto:", "tel:"),
                ):
                    try:
                        Gio.AppInfo.launch_default_for_uri(uri, None)
                    except GLib.Error as exc:
                        print(f"Folio could not open external link: {exc}")
                # Do not create a second WebKit view. WebKitGTK 6 aborts on
                # this path for popup features such as target=_blank.
                decision.ignore()
                return True
            if decision_type != WebKit.PolicyDecisionType.NAVIGATION_ACTION:
                return False
            action = decision.get_navigation_action()
            uri = action.get_request().get_uri()
            if uri.startswith(("http://127.0.0.1:", "http://localhost:")):
                return False
            if action.is_user_gesture() and uri.startswith(
                ("http://", "https://", "mailto:", "tel:"),
            ):
                try:
                    Gio.AppInfo.launch_default_for_uri(uri, None)
                except GLib.Error as exc:
                    print(f"Folio could not open external link: {exc}")
                decision.ignore()
                return True
            return False

        def open_project_folder(self, _button):
            if self.project is None:
                return
            try:
                Gio.AppInfo.launch_default_for_uri(self.project.as_uri(), None)
            except GLib.Error as exc:
                self.show_error("Could not open the project folder", str(exc))

        def show_editor_or_project_picker(self):
            if self.webview is not None:
                page = self.webview.get_parent()
                if page is not None:
                    self.content.set_visible_child(page)
                    return
            self.content.set_visible_child_name("project-picker")

        def build_site(self, _button):
            if self.project is None or self.build_in_progress:
                return
            dialog = Gtk.AlertDialog(
                message="Build the saved project?",
                detail="Save any unsaved post changes in the editor first.",
            )
            dialog.set_buttons(["Cancel", "Build published site"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            dialog.choose(self.window, None, self.build_choice)

        def build_choice(self, dialog, result):
            try:
                if dialog.choose_finish(result) != 1:
                    return
            except GLib.Error:
                return
            project_path = self.project
            if project_path is None:
                return
            self.build_in_progress = True
            self.build_button.set_sensitive(False)
            self.open_button.set_sensitive(False)
            self.loading_label.set_text("Building published site…")
            self.content.set_visible_child_name("loading")
            threading.Thread(
                target=self.build_worker,
                args=(project_path,),
                daemon=True,
                name="folio-published-build",
            ).start()

        def build_worker(self, project_path):
            result, error = _desktop_build_result(project_path)
            GLib.idle_add(self.build_finished, result, error)

        def build_finished(self, result, error):
            self.build_in_progress = False
            self.open_button.set_sensitive(True)
            self.build_button.set_sensitive(self.project is not None)
            if error:
                self.show_editor_or_project_picker()
                self.show_error("Build failed", error)
                return GLib.SOURCE_REMOVE
            published, drafts, output_dir = result
            self.show_editor_or_project_picker()
            dialog = Gtk.AlertDialog(
                message="Published site built",
                detail=(
                    f"Built {published} published post(s), skipped {drafts} draft(s), "
                    f"to {output_dir}."
                ),
            )
            dialog.set_buttons(["OK"])
            dialog.choose(self.window, None, lambda alert, response: self.dismiss_alert(alert, response))
            return GLib.SOURCE_REMOVE

        @staticmethod
        def dismiss_alert(dialog, result):
            try:
                dialog.choose_finish(result)
            except GLib.Error:
                pass
            return GLib.SOURCE_REMOVE

        def show_error(self, title, detail):
            dialog = Gtk.AlertDialog(message=title, detail=detail)
            dialog.set_buttons(["OK"])
            dialog.choose(self.window, None, self.dismiss_alert)

        def schedule_window_state_save(self, *_args):
            if self.state_save_source:
                GLib.source_remove(self.state_save_source)
            self.state_save_source = GLib.timeout_add(500, self.save_window_state)

        def save_window_state(self):
            self.state_save_source = 0
            if self.window is None:
                return GLib.SOURCE_REMOVE
            width = self.window.get_width()
            height = self.window.get_height()
            maximized = self.window.is_maximized()
            if not maximized and width >= 720 and height >= 540:
                self.window_state["width"] = width
                self.window_state["height"] = height
            self.window_state["maximized"] = maximized
            try:
                _save_window_state(
                    self.window_state["width"],
                    self.window_state["height"],
                    self.window_state["maximized"],
                )
            except OSError as exc:
                print(f"Folio could not save window size: {exc}")
            return GLib.SOURCE_REMOVE

        def stop_server(self):
            server = self.server
            self.server = None
            if server is not None:
                server.stop()

        def close_requested(self, _window):
            if self.close_allowed:
                self.finish_close()
                return False
            if self.build_in_progress:
                self.show_toast("Wait for the build to finish before closing Folio.")
                return True
            if self.webview is None:
                self.finish_close()
                return False
            if self.close_check_pending:
                return True
            self.close_check_pending = True
            self.webview.evaluate_javascript(
                "Boolean(window.__folioHasUnsavedStreamPosts)",
                -1,
                None,
                None,
                None,
                self.close_dirty_check,
                None,
            )
            return True

        def close_dirty_check(self, webview, result, _data):
            self.close_check_pending = False
            try:
                has_unsaved = webview.evaluate_javascript_finish(result).to_boolean()
            except GLib.Error as exc:
                self.show_error("Could not check for unsaved changes", str(exc))
                return
            if not has_unsaved:
                self.close_allowed = True
                self.window.close()
                return
            dialog = Gtk.AlertDialog(
                message="Unsaved post changes",
                detail="Close Folio and discard unsaved changes in the Posts workspace?",
            )
            dialog.set_buttons(["Keep editing", "Discard and close"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(0)
            dialog.choose(self.window, None, self.close_choice)

        def close_choice(self, dialog, result):
            try:
                if dialog.choose_finish(result) == 1:
                    self.close_allowed = True
                    self.window.close()
            except GLib.Error:
                return

        def finish_close(self):
            if self.state_save_source:
                GLib.source_remove(self.state_save_source)
                self.state_save_source = 0
            self.save_window_state()
            self.retire_webview()
            self.stop_server()
            return False

    application = FolioApplication()

    def quit_from_signal():
        application.quit()
        return GLib.SOURCE_REMOVE

    for signum in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, quit_from_signal)
    try:
        return application.run([])
    finally:
        application.save_window_state()
        application.retire_webview()
        application.stop_server()
