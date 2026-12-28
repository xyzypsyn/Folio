import ast
import os
import socket
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from unittest.mock import patch

from src.desktop import (
    _DownloadSessionBinding,
    _desktop_build_result,
    resolve_desktop_project,
    start_authoring_server,
)
from src.frontmatter import SourceError
from src.workspaces import initialize_author_project


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DesktopShellTests(unittest.TestCase):
    def test_download_listener_follows_active_view_across_project_switches(self):
        class SharedSession:
            def __init__(self):
                self.handlers = {}
                self.next_id = 1

            def connect(self, signal, callback):
                self.assert_signal(signal)
                handler_id = self.next_id
                self.next_id += 1
                self.handlers[handler_id] = callback
                return handler_id

            def disconnect(self, handler_id):
                del self.handlers[handler_id]

            @staticmethod
            def assert_signal(signal):
                if signal != "download-started":
                    raise AssertionError(signal)

            def start_download(self):
                for callback in tuple(self.handlers.values()):
                    callback()

        session = SharedSession()
        binding = _DownloadSessionBinding()
        calls = []
        binding.bind(session, lambda: calls.append("first"))
        session.start_download()
        binding.bind(session, lambda: calls.append("second"))
        session.start_download()
        self.assertEqual(calls, ["first", "second"])
        self.assertEqual(len(session.handlers), 1)
        binding.release()
        binding.release()
        session.start_download()
        self.assertEqual(calls, ["first", "second"])

    def test_authoring_server_uses_ephemeral_loopback_port_and_stops(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            server = start_authoring_server(project)
            parsed = urlsplit(server.url)
            address = (parsed.hostname, parsed.port)
            try:
                self.assertEqual(parsed.hostname, "127.0.0.1")
                self.assertNotEqual(parsed.port, 0)
                with urlopen(server.url, timeout=3) as response:
                    self.assertEqual(response.status, 200)
            finally:
                server.stop()

            with self.assertRaises(OSError):
                socket.create_connection(address, timeout=0.2)

    def test_stopping_and_switching_projects_closes_authoring_and_preview_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first_project = initialize_author_project(root / "first site")
            second_project = initialize_author_project(root / "second site")

            def open_separate_preview(server):
                client = server.app.test_client()
                client.get("/")
                with client.session_transaction() as session:
                    csrf_token = session["csrf_token"]
                response = client.post(
                    "/api/built-site-preview",
                    data={"csrf_token": csrf_token},
                )
                self.assertEqual(response.status_code, 200, response.data)
                return urlsplit(response.json["url"])

            def accepts_connections(address):
                try:
                    with socket.create_connection(address, timeout=0.2):
                        return True
                except OSError:
                    return False

            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(root / "cache")},
            ):
                first = start_authoring_server(first_project)
                self.addCleanup(first.stop)
                first_authoring = urlsplit(first.url)
                first_preview = open_separate_preview(first)
                with urlopen(first_preview.geturl(), timeout=2) as response:
                    self.assertEqual(response.status, 200)
                first_addresses = [
                    (first_authoring.hostname, first_authoring.port),
                    (first_preview.hostname, first_preview.port),
                ]

                first.stop()
                first.stop()
                self.assertFalse(accepts_connections(first_addresses[0]))
                self.assertFalse(accepts_connections(first_addresses[1]))

                second = start_authoring_server(second_project)
                self.addCleanup(second.stop)
                second_authoring = urlsplit(second.url)
                second_preview = open_separate_preview(second)
                with urlopen(second_preview.geturl(), timeout=2) as response:
                    self.assertEqual(response.status, 200)
                second_addresses = [
                    (second_authoring.hostname, second_authoring.port),
                    (second_preview.hostname, second_preview.port),
                ]
                second.stop()
                self.assertFalse(accepts_connections(second_addresses[0]))
                self.assertFalse(accepts_connections(second_addresses[1]))

    def test_desktop_build_result_reports_template_errors_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "site")
            config = root / "config.toml"
            original_config = config.read_text(encoding="utf-8")
            self.assertIn("sync_program_assets = true", original_config)
            config.write_text(
                original_config.replace(
                    "sync_program_assets = true",
                    "sync_program_assets = false",
                ),
                encoding="utf-8",
            )
            (root / "templates/index.html.jinja").write_text(
                "{% if %}",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(Path(temporary) / "cache")},
            ):
                result, error = _desktop_build_result(root)

            self.assertIsNone(result)
            self.assertIn("Expected an expression", error)

            with patch(
                "src.desktop.build_published_site",
                return_value=(0, 0, root / "build"),
            ):
                retry_result, retry_error = _desktop_build_result(root)
            self.assertEqual(retry_result, (0, 0, root / "build"))
            self.assertIsNone(retry_error)

    def test_missing_project_uses_shared_workspace_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(SourceError, "No current or remembered"):
                resolve_desktop_project(cwd=root, state_file=root / "state.json")

    def test_explicit_missing_project_reports_its_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            missing = root / "missing-site"
            with self.assertRaisesRegex(SourceError, str(missing)):
                resolve_desktop_project(
                    missing,
                    cwd=root,
                    state_file=root / "state.json",
                )

    def test_server_start_failure_closes_server_resources(self):
        with patch("src.desktop.AuthoringServer") as server_type:
            server = server_type.return_value
            server.start.side_effect = OSError("port unavailable")
            with self.assertRaisesRegex(OSError, "port unavailable"):
                start_authoring_server(Path("/unused/project"))
        server.stop.assert_called_once_with()

    def test_shell_does_not_import_or_construct_legacy_editor_widgets(self):
        source = (PROJECT_ROOT / "src/desktop.py").read_text(encoding="utf-8")
        module = ast.parse(source)
        legacy_imports = [
            node for node in ast.walk(module)
            if isinstance(node, ast.ImportFrom)
            and node.module
            and "desktop_gtk_experimental" in node.module
        ]
        legacy_widgets = [
            node for node in ast.walk(module)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "Gtk"
            and node.attr in {"TextView", "ListBox", "TextBuffer"}
        ]
        self.assertEqual(legacy_imports, [])
        self.assertEqual(legacy_widgets, [])

    def test_shell_avoids_webkit_child_views_for_new_window_actions(self):
        source = (PROJECT_ROOT / "src/desktop.py").read_text(encoding="utf-8")
        self.assertIn("PolicyDecisionType.NEW_WINDOW_ACTION", source)
        self.assertIn("decision.ignore()", source)
        self.assertNotIn('connect("create"', source)
        self.assertNotIn("def create_child_webview", source)

    def test_shell_checks_unsaved_stream_edits_before_project_switch_or_close(self):
        source = (PROJECT_ROOT / "src/desktop.py").read_text(encoding="utf-8")
        self.assertIn("window.__folioHasUnsavedStreamPosts", source)
        self.assertIn("project_switch_dirty_check", source)
        self.assertIn("close_dirty_check", source)
        self.assertIn("Discard and open project", source)
        self.assertIn("Discard and close", source)

    def test_shell_makes_webkit_editor_focusable_for_accessibility(self):
        source = (PROJECT_ROOT / "src/desktop.py").read_text(encoding="utf-8")
        self.assertIn("self.webview.set_focusable(True)", source)

    def test_header_build_worker_receives_only_the_project_argument(self):
        module = ast.parse(
            (PROJECT_ROOT / "src/desktop.py").read_text(encoding="utf-8")
        )
        build_choice = next(
            node for node in ast.walk(module)
            if isinstance(node, ast.FunctionDef) and node.name == "build_choice"
        )
        thread_call = next(
            node for node in ast.walk(build_choice)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "Thread"
        )
        thread_args = next(
            keyword.value for keyword in thread_call.keywords
            if keyword.arg == "args"
        )
        self.assertEqual(
            [ast.unparse(argument) for argument in thread_args.elts],
            ["project_path"],
        )


if __name__ == "__main__":
    unittest.main()
