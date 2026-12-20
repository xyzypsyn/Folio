import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen

from src.preview_server import LocalPreviewServer


class LocalPreviewServerTests(unittest.TestCase):
    def test_serves_preview_files_over_loopback_and_stops(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "index.html").write_text("<p>preview</p>", encoding="utf-8")
            server = LocalPreviewServer(root)
            try:
                self.assertTrue(server.base_url.startswith("http://127.0.0.1:"))
                with urlopen(server.base_url + "index.html", timeout=2) as response:
                    self.assertEqual(response.read().decode(), "<p>preview</p>")
            finally:
                server.close()
