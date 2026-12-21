import json
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.submissions import list_submissions
from src.webapp import create_app


class SubmissionsTests(unittest.TestCase):
    def test_reads_remote_d1_and_escapes_submitted_html(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.toml").write_text(
                '[site]\ntitle = "Test"\n[paths]\nposts = "content/posts"\n',
                encoding="utf-8",
            )
            result = subprocess.CompletedProcess(
                args=["wrangler"], returncode=0,
                stdout=json.dumps([{"results": [{
                    "id": "one", "created_at": "2026-12-19T00:00:00Z",
                    "data": json.dumps({"name": "<script>alert(1)</script>", "message": "Hello"}),
                }], "success": True}]), stderr="",
            )
            with (
                patch("src.submissions.find_wrangler", return_value="/usr/bin/wrangler"),
                patch("src.submissions.check_wrangler_login"),
                patch("src.submissions.subprocess.run", return_value=result) as run,
            ):
                records, has_next = list_submissions(root)
                self.assertFalse(has_next)
                self.assertEqual(records[0]["fields"]["message"], "Hello")
                self.assertIn("folio-submissions", run.call_args.args[0])
                self.assertIn("--remote", run.call_args.args[0])
                app = create_app(root)
                app.testing = True
                page = app.test_client().get("/submissions")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"&lt;script&gt;", page.data)
            self.assertNotIn(b"<script>alert(1)</script>", page.data)

    def test_settings_can_select_d1_database(self) -> None:
        from src.site_settings import project_settings, save_project_settings
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.toml").write_text(
                '[site]\ntitle = "Test"\n[paths]\noutput = "build"\n',
                encoding="utf-8",
            )
            save_project_settings(
                root, output="build", pages_enabled=False,
                project_name="", branch="", submissions_database="my-inbox",
            )
            self.assertEqual(project_settings(root)["submissions_database"], "my-inbox")

    def test_desktop_stream_shows_sanitized_wrangler_error_as_it_arrives(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.toml").write_text(
                '[site]\ntitle = "Test"\n[paths]\nposts = "content/posts"\n',
                encoding="utf-8",
            )
            process = SimpleNamespace(
                stdout=StringIO(""),
                stderr=StringIO(
                    "Couldn't find a D1 DB with name or binding 'folio-submissions'.\n"
                    "API token=super-secret-value\n"
                    "Authorization: Bearer another-secret-value\n"
                ),
                returncode=1,
                poll=lambda: 1,
                wait=lambda timeout=None: 1,
                kill=lambda: None,
            )
            app = create_app(root)
            app.testing = True
            with (
                patch("src.submissions.find_wrangler", return_value="/usr/bin/wrangler"),
                patch("src.submissions.check_wrangler_login"),
                patch("src.submissions.subprocess.Popen", return_value=process),
            ):
                client = app.test_client()
                page = client.get("/submissions?desktop=1")
                response = client.get("/api/submissions/stream?page=1")
                body = response.get_data(as_text=True)

            self.assertEqual(page.status_code, 200)
            self.assertIn(b"submissions.js", page.data)
            self.assertEqual(response.mimetype, "text/event-stream")
            self.assertIn("event: status", body)
            self.assertIn("event: output", body)
            self.assertIn("Couldn't find a D1 DB with name or binding 'folio-submissions'.", body)
            self.assertIn("API token=[redacted]", body)
            self.assertNotIn("super-secret-value", body)
            self.assertIn("Authorization: [redacted]", body)
            self.assertNotIn("another-secret-value", body)
            self.assertIn("event: error", body)
