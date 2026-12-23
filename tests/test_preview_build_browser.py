"""Optional Chromium checks for preview modes and build controls."""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from src.authoring import create_post, get_post_record
from src.builder import build
from src.site_clear import clear_site
from src.webapp import AuthoringServer
from src.workspaces import initialize_author_project

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


CHROMIUM = os.environ.get("FOLIO_TEST_CHROMIUM")


@unittest.skipUnless(sync_playwright is not None, "Playwright is optional")
class PreviewBuildBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(
                headless=True,
                executable_path=CHROMIUM,
            )
        except Exception as exc:
            cls.playwright.stop()
            raise unittest.SkipTest(f"Chromium is unavailable: {exc}") from exc

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="folio-preview-build-")
        self.addCleanup(self.temporary.cleanup)
        self.root = initialize_author_project(Path(self.temporary.name) / "Journal")
        self.cache_patch = patch.dict(
            os.environ,
            {"XDG_CACHE_HOME": str(Path(self.temporary.name) / "cache")},
        )
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)
        self.server = AuthoringServer(self.root)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 1100})
        self.page.set_default_timeout(8000)
        self.addCleanup(self.page.close)

    def test_browser_refresh_rebuilds_draft_preview_with_new_media(self) -> None:
        self.page.goto(self.server.url)
        popups = []
        self.page.on("popup", lambda popup: popups.append(popup))
        attachment = self.root / "draft-attachment.txt"
        attachment.write_text("Draft attachment payload", encoding="utf-8")
        create_post(
            self.root,
            slug="fresh-draft",
            title="Fresh draft preview",
            status="draft",
            timestamp="2026-12-22T00:00:00Z",
            items=[
                {"type": "text", "text": "Refresh must include this draft."},
                {"type": "document", "title": "Attached note", "path": attachment},
            ],
        )

        with self.page.expect_response("**/api/built-site-preview") as refreshed:
            self.page.locator("#refresh-preview-button").click()

        self.assertTrue(refreshed.value.ok, refreshed.value.status)
        self.assertTrue(refreshed.value.json()["drafts_included"])
        self.assertTrue(refreshed.value.json()["inline_preview"])
        self.assertEqual(refreshed.value.json()["url"], "/preview/")
        self.assertEqual(popups, [])
        record = get_post_record(self.root, "fresh-draft")
        media_filename = record["items"][1]["file"]
        preview = (self.root / ".author-preview/index.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("Fresh draft preview", preview)
        self.assertIn("Refresh must include this draft.", preview)
        self.assertIn(media_filename, preview)
        self.assertEqual(
            (self.root / ".author-preview/vv" / media_filename).read_text(
                encoding="utf-8"
            ),
            "Draft attachment payload",
        )
        self.assertEqual(
            self.page.locator("#preview-frame").get_attribute("src").split("?", 1)[0],
            "/preview/",
        )
        self.assertEqual(
            self.page.locator("#open-preview").get_attribute("href").split("?", 1)[0],
            "/preview/",
        )

    def test_published_mode_uses_last_build_and_one_build_click_runs_once(self) -> None:
        create_post(
            self.root,
            slug="published-entry",
            title="Published entry",
            status="published",
            timestamp="2026-12-21T00:00:00Z",
            items=[{"type": "text", "text": "Public content."}],
        )
        build(self.root)
        requests: list[str] = []
        self.page.on(
            "request",
            lambda request: requests.append(urlsplit(request.url).path),
        )
        self.page.goto(self.server.url + "preview-build?desktop=1")
        requests.clear()

        self.page.locator('[data-preview-mode="published"]').click()
        self.assertEqual(
            self.page.locator("#dedicated-preview-frame").get_attribute("src").split("?", 1)[0],
            "/published-preview/",
        )
        self.assertEqual(
            self.page.locator("#dedicated-preview-open-browser").get_attribute("href"),
            "/published-preview/",
        )
        self.assertNotIn("/api/build", requests)
        self.assertNotIn("/api/built-site-preview", requests)

        with self.page.expect_response("**/api/build") as built:
            self.page.locator("#preview-build-published").click()
        self.assertTrue(built.value.ok, built.value.status)
        self.page.wait_for_function(
            "document.querySelector('#dedicated-build-status').textContent.includes('Showing the last published build')"
        )
        self.assertEqual(requests.count("/api/build"), 1)
        self.assertEqual(requests.count("/api/built-site-preview"), 0)

    def test_published_mode_displays_the_empty_index_from_clear_site(self) -> None:
        create_post(
            self.root,
            slug="retained-post",
            title="Retained post",
            status="published",
            timestamp="2026-12-21T00:00:00Z",
            items=[{"type": "text", "text": "Source stays in the project."}],
        )
        clear_site(self.root, keep_data=True, message="Temporarily closed")
        requests: list[str] = []
        self.page.on(
            "request",
            lambda request: requests.append(urlsplit(request.url).path),
        )
        self.page.goto(self.server.url + "preview-build?desktop=1")
        requests.clear()

        self.page.locator('[data-preview-mode="published"]').click()

        frame = self.page.frame_locator("#dedicated-preview-frame")
        self.assertIn("Temporarily closed", frame.locator("body").inner_text())
        self.assertNotIn("Retained post", frame.locator("body").inner_text())
        self.assertNotIn("/api/build", requests)
        self.assertNotIn("/api/built-site-preview", requests)

    def test_published_mode_explains_missing_build_and_ignores_stale_draft_response(self) -> None:
        create_post(
            self.root,
            slug="published-entry",
            title="Published entry",
            status="published",
            timestamp="2026-12-21T00:00:00Z",
            items=[{"type": "text", "text": "Public content."}],
        )
        self.page.goto(self.server.url + "preview-build?desktop=1")
        self.page.locator('[data-preview-mode="published"]').click()
        self.assertIn(
            "Build build/ before previewing published output.",
            self.page.locator("#dedicated-build-status").inner_text(),
        )
        self.assertTrue(
            self.page.locator("#dedicated-preview-open-browser").is_hidden()
        )

        build(self.root)
        self.page.reload()
        from src import webapp

        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        original_build = webapp.build

        def delay_draft_build(*args, **kwargs):
            if kwargs.get("include_drafts"):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("draft preview test timed out")
            try:
                return original_build(*args, **kwargs)
            finally:
                if kwargs.get("include_drafts"):
                    finished.set()

        try:
            with patch("src.webapp.build", side_effect=delay_draft_build):
                self.page.locator('[data-preview-mode="draft"]').click()
                self.assertTrue(entered.wait(3), "draft refresh did not reach the server")
                self.page.locator('[data-preview-mode="published"]').click()
                self.page.wait_for_function(
                    "document.querySelector('#dedicated-build-status').textContent === 'Showing the last published build.'"
                )
                release.set()
                self.assertTrue(finished.wait(3), "delayed draft build did not finish")
                self.page.wait_for_timeout(250)

            self.assertTrue(
                self.page.locator('[data-preview-mode="published"]').get_attribute(
                    "aria-pressed"
                )
                == "true"
            )
            self.assertEqual(
                self.page.locator("#dedicated-preview-frame").get_attribute("src").split("?", 1)[0],
                "/published-preview/",
            )
            self.assertEqual(
                self.page.locator("#dedicated-preview-open-browser").get_attribute("href"),
                "/published-preview/",
            )
        finally:
            release.set()

    def test_failed_draft_refresh_keeps_preview_labels_consistent(self) -> None:
        create_post(
            self.root,
            slug="published-entry",
            title="Published entry",
            status="published",
            timestamp="2026-12-21T00:00:00Z",
            items=[{"type": "text", "text": "Public content."}],
        )
        build(self.root)
        self.page.goto(self.server.url + "preview-build?desktop=1")
        self.page.locator('[data-preview-mode="published"]').click()
        self.page.route("**/api/built-site-preview", lambda route: route.abort())

        self.page.locator('[data-preview-mode="draft"]').click()
        self.page.wait_for_function(
            "document.querySelector('#dedicated-build-status').dataset.state === 'error'"
        )

        self.assertEqual(
            self.page.locator('[data-preview-mode="draft"]').get_attribute("aria-pressed"),
            "true",
        )
        self.assertIn(
            "Draft preview includes drafts",
            self.page.locator("#dedicated-preview-description").inner_text(),
        )
        self.assertEqual(
            self.page.locator("#dedicated-preview-frame").get_attribute("src"),
            "about:blank",
        )
        self.assertEqual(
            self.page.locator("#dedicated-preview-open-browser").get_attribute("href"),
            "/preview/",
        )


if __name__ == "__main__":
    unittest.main()
