import ast
import socket
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from unittest.mock import patch

from src.desktop import resolve_desktop_project, start_authoring_server
from src.frontmatter import SourceError
from src.workspaces import initialize_author_project


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DesktopShellTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
