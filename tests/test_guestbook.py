import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.builder import build
from src.guestbook import list_guestbook, update_guestbook_entry
from src.webapp import create_app
from src.workspaces import initialize_author_project


class GuestbookTests(unittest.TestCase):
    def test_desktop_inbox_loads_before_remote_query(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "site")
            app = create_app(root)
            client = app.test_client()
            entry = {
                "id": "00000000-0000-4000-8000-000000000001",
                "name": "Visitor", "message": "Private hello",
                "visibility": "private", "hidden": 0,
                "created_at": "2026-12-24T00:00:00Z", "handled_at": None,
            }
            with patch("src.webapp.list_guestbook", return_value=([entry], False)) as query:
                page = client.get("/guestbook-inbox?desktop=1")
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"Loading Guestbook messages", page.data)
                self.assertIn(b"guestbook_inbox.js", page.data)
                query.assert_not_called()
                result = client.get("/api/guestbook-inbox?page=1")
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json["entries"], [entry])
                query.assert_called_once_with(root, 1)

    def test_published_and_draft_builds_include_hidden_by_default_guestbook(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "site")
            build(root)
            output = root / "build"
            self.assertTrue((output / "guestbook.html").is_file())
            self.assertTrue((output / "guestbook.js").is_file())
            guestbook_page = (output / "guestbook.html").read_text()
            self.assertIn("Everything posted here is public immediately", guestbook_page)
            self.assertNotIn('name="visibility"', guestbook_page)
            self.assertIn("Post publicly", guestbook_page)
            self.assertIn('placeholder="Anonymous"', guestbook_page)
            self.assertIn('rows="2"', guestbook_page)
            self.assertIn('placeholder="Optional message"', guestbook_page)
            self.assertNotIn('name="message" rows="2" maxlength="2000" required', guestbook_page)
            self.assertIn("Send a private message", (output / "submit.html").read_text())
            self.assertTrue((output / "_routes.json").is_file())
            self.assertEqual(json.loads((output / "_routes.json").read_text())["include"], ["/api/*"])
            self.assertNotIn('href="./guestbook.html"', (output / "index.html").read_text())
            self.assertTrue((root / "functions/api/guestbook.js").is_file())
            config = root / "config.toml"
            config.write_text(config.read_text().replace(
                'title = "My Journal"', 'title = "My Journal"\nshow_guestbook_link = true'
            ))
            build(root, include_drafts=True)
            self.assertIn('href="./guestbook.html"',
                (root / ".author-preview/index.html").read_text())
            build(root)
            self.assertIn('href="./guestbook.html"', (output / "index.html").read_text())

    def test_text_header_order_is_consistent_across_site_pages(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "site")
            config = root / "config.toml"
            config.write_text(config.read_text().replace(
                'title = "My Journal"',
                'title = "My Journal"\nshow_submit_link = true\n'
                'show_guestbook_link = true\nrss_enabled = true\n'
                'email = "writer@example.test"\nphone = "+1 555 0000"',
            ))
            build(root)
            for name in ("index.html", "submit.html", "guestbook.html"):
                output = (root / "build" / name).read_text()
                positions = [output.index(marker) for marker in (
                    'class="site-title"', 'mailto:writer@example.test',
                    'tel:', 'class="site-rss-link"',
                    'class="site-guestbook-link"', 'class="site-submit-link"',
                )]
                self.assertEqual(positions, sorted(positions), name)

    def test_owner_query_and_hide_use_configured_guestbook_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.toml").write_text(
                '[site]\ntitle = "Test"\n[guestbook]\ndatabase = "f21-guestbook"\n'
            )
            result = subprocess.CompletedProcess(args=[], returncode=0,
                stdout=json.dumps([{"results": [{
                    "id": "00000000-0000-4000-8000-000000000001", "name": "Visitor",
                    "message": "Hello", "visibility": "public", "hidden": 0,
                    "created_at": "2026-12-24T00:00:00Z", "handled_at": None,
                }]}]), stderr="")
            with (
                patch("src.guestbook.find_wrangler", return_value="/usr/bin/wrangler"),
                patch("src.guestbook.check_wrangler_login"),
                patch("src.guestbook.subprocess.run", return_value=result) as run,
            ):
                entries, has_next = list_guestbook(root)
                self.assertEqual(entries[0]["name"], "Visitor")
                self.assertFalse(has_next)
                update_guestbook_entry(root, entries[0]["id"], "hide")
                self.assertIn("f21-guestbook", run.call_args.args[0])
                self.assertIn("SET hidden = 1", run.call_args.args[0][-2])


if __name__ == "__main__":
    unittest.main()
