"""GTK application shell for Folio's local browser editor."""

from pathlib import Path

from .desktop_model import create_project, open_project
from .frontmatter import SourceError
from .webapp import AuthoringServer
from .workspaces import load_workspace_state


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
            self.server = None
            self.webview = None

        def do_activate(self):
            if self.window is not None:
                self.window.present()
                return

            self.window = Adw.ApplicationWindow(
                application=self,
                title="Folio",
                default_width=1280,
                default_height=820,
            )
            self.window.connect("close-request", self.close_requested)
            self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.window.set_content(self.root)

            self.header = Gtk.HeaderBar()
            self.header.set_title_widget(Gtk.Label(label="Folio"))
            self.root.append(self.header)
            self.content = Gtk.Stack(hexpand=True, vexpand=True)
            self.root.append(self.content)
            self.show_project_picker()
            if project is not None:
                self.activate_project(project)
            self.window.present()

        def show_project_picker(self):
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
                label="Open a Folio site project",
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
            self.project_status = Gtk.Label(xalign=0, wrap=True)
            page.append(self.project_status)

            try:
                state = load_workspace_state()
                recent = state.get("recent_projects", [])
            except SourceError as exc:
                recent = []
                self.project_status.set_text(str(exc))
            if recent:
                page.append(Gtk.Label(label="Recent projects", xalign=0))
                for recent_path in recent:
                    button = Gtk.Button(
                        label=Path(recent_path).name or recent_path,
                        tooltip_text=recent_path,
                        halign=Gtk.Align.FILL,
                    )
                    button.connect("clicked", self.open_project_path, Path(recent_path))
                    page.append(button)

            self.content.add_named(page, "project-picker")
            self.content.set_visible_child_name("project-picker")

        def choose_project(self, _button):
            dialog = Gtk.FileDialog(title="Choose a Folio site project")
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
                selected = create_project(Path(value).expanduser())
            except (OSError, SourceError, ValueError) as exc:
                self.project_status.set_text(str(exc))
                return
            self.load_editor(selected)

        def open_project_path(self, _button, path):
            try:
                selected = open_project(path)
            except (OSError, SourceError, ValueError) as exc:
                self.project_status.set_text(str(exc))
                return
            self.load_editor(selected)

        def load_editor(self, selected):
            self.stop_server()
            try:
                self.server = AuthoringServer(selected)
                self.server.start()
            except (OSError, RuntimeError) as exc:
                self.server = None
                self.project_status.set_text(f"Could not start the local editor: {exc}")
                self.content.set_visible_child_name("project-picker")
                return
            self.webview = WebKit.WebView(hexpand=True, vexpand=True)
            self.webview.connect("create", self.create_child_webview)
            self.webview.connect("decide-policy", self.decide_navigation)
            self.webview.load_uri(self.server.url)
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.append(self.webview)
            page_name = f"editor-{id(self.webview)}"
            self.content.add_named(page, page_name)
            self.content.set_visible_child_name(page_name)
            self.header.set_title_widget(Gtk.Label(
                label=f"Folio · {selected.name or selected}",
            ))

        def create_child_webview(self, _webview, _navigation_action):
            window = Adw.ApplicationWindow(
                application=self,
                title="Folio preview",
                default_width=1100,
                default_height=760,
            )
            child = WebKit.WebView(hexpand=True, vexpand=True)
            child.connect("decide-policy", self.decide_navigation)
            window.set_content(child)
            window.present()
            return child

        @staticmethod
        def decide_navigation(_webview, decision, decision_type):
            if decision_type != WebKit.PolicyDecisionType.NAVIGATION_ACTION:
                return False
            action = decision.get_navigation_action()
            request = action.get_request()
            uri = request.get_uri()
            if uri.startswith(("http://127.0.0.1:", "http://localhost:")):
                return False
            if action.is_user_gesture() and uri.startswith(
                ("http://", "https://", "mailto:"),
            ):
                try:
                    Gio.AppInfo.launch_default_for_uri(uri, None)
                except GLib.Error:
                    pass
                decision.ignore()
                return True
            return False

        def stop_server(self):
            if self.server is not None:
                self.server.stop()
                self.server = None

        def close_requested(self, _window):
            self.stop_server()
            return False

    application = FolioApplication()
    return application.run([])
