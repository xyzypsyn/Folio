"""Optional Chromium regression checks for live desktop stream editors.

Run with Playwright installed and FOLIO_TEST_CHROMIUM set to a browser binary.
Playwright is intentionally not an application dependency.
"""
import os
import tempfile
import unittest
from pathlib import Path

from src.authoring import create_post, get_post_record
from src.webapp import AuthoringServer
from src.workspaces import initialize_author_project

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHROMIUM = os.environ.get("FOLIO_TEST_CHROMIUM")


@unittest.skipUnless(sync_playwright is not None, "Playwright is optional")
class DesktopStreamBrowserTests(unittest.TestCase):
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
        self.temporary = tempfile.TemporaryDirectory(prefix="folio-stream-browser-")
        self.addCleanup(self.temporary.cleanup)
        root = initialize_author_project(Path(self.temporary.name) / "Journal")
        for slug, second in (("alpha", 0), ("beta", 1)):
            create_post(
                root,
                slug=slug,
                title=slug.capitalize(),
                status="draft",
                timestamp=f"2026-12-20T00:00:{second:02d}Z",
                items=[{"type": "text", "html": f"<p>{slug} body</p>"}],
            )
        self.root = root
        self.server = AuthoringServer(root)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.page = self.browser.new_page(viewport={"width": 1500, "height": 1800})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(8000)
        self.page.on("dialog", lambda dialog: dialog.dismiss())
        self.page.goto(self.server.url + "posts?desktop=1")
        self.editor("alpha").locator("#post-title").wait_for()
        self.editor("beta").locator("#post-title").wait_for()
        self.editor("beta").locator("#post-title").fill("Beta unsaved revision")
        self.page.wait_for_function("window.__folioHasUnsavedStreamPosts === true")

    def editor(self, slug: str):
        return self.page.frame_locator(
            f'.stream-post[data-post-slug="{slug}"] iframe'
        )

    def assert_beta_edit_preserved(self) -> None:
        from playwright.sync_api import expect

        expect(self.editor("beta").locator("#post-title")).to_have_value(
            "Beta unsaved revision"
        )
        self.assertTrue(self.page.evaluate("Boolean(window.__folioHasUnsavedStreamPosts)"))

    def test_new_post_keeps_unsaved_neighbor(self) -> None:
        self.page.locator("#desktop-new-post").click()
        self.page.locator('.stream-post[data-new="true"]').wait_for()
        self.assert_beta_edit_preserved()

    def test_saving_other_post_keeps_unsaved_neighbor(self) -> None:
        alpha = self.editor("alpha")
        alpha.locator("#post-title").fill("Alpha updated")
        with self.page.expect_response("**/api/posts/alpha") as saved:
            alpha.locator("[data-save-post]").first.click()
        self.assertTrue(saved.value.ok, saved.value.status)
        self.assertEqual(get_post_record(self.root, "alpha")["title"], "Alpha updated")
        self.assert_beta_edit_preserved()

    def test_keyboard_save_keeps_unsaved_neighbor(self) -> None:
        from playwright.sync_api import expect

        alpha = self.editor("alpha")
        alpha.locator("#post-title").fill("Alpha keyboard save")
        with self.page.expect_response("**/api/posts/alpha") as saved:
            alpha.locator("#post-title").press("Control+s")
        self.assertTrue(saved.value.ok, saved.value.status)
        self.assertEqual(
            get_post_record(self.root, "alpha")["title"], "Alpha keyboard save"
        )
        expect(self.editor("beta").locator("#post-title")).to_have_value(
            "Beta unsaved revision"
        )
        self.assertTrue(self.page.evaluate("Boolean(window.__folioHasUnsavedStreamPosts)"))

    def add_older_posts(self) -> None:
        from playwright.sync_api import expect

        beta = self.editor("beta")
        with self.page.expect_response("**/api/posts/beta") as beta_saved:
            beta.locator("[data-save-post]").first.click()
        self.assertTrue(beta_saved.value.ok, beta_saved.value.status)
        self.page.wait_for_function("window.__folioHasUnsavedStreamPosts === false")

        for index in range(10):
            create_post(
                self.root,
                slug=f"older-{index:02d}",
                title=f"Older {index:02d}",
                status="draft",
                timestamp=f"2026-12-19T00:00:{index:02d}Z",
                items=[{"type": "text", "html": "<p>Older body</p>"}],
            )

        self.page.goto(self.server.url + "posts?desktop=1")
        expect(self.page.locator("#desktop-post-stream .stream-post")).to_have_count(8)

    def test_paging_and_search(self) -> None:
        from playwright.sync_api import expect

        self.add_older_posts()
        self.page.locator("#desktop-stream-load-more").click()
        expect(self.page.locator("#desktop-post-stream .stream-post")).to_have_count(12)
        self.page.locator(
            '.stream-post[data-post-slug="older-09"]'
        ).wait_for()
        search = self.page.locator("#desktop-post-filter")
        search.fill("older-09")
        self.page.locator(
            '.desktop-post-list [data-post-slug="older-09"]'
        ).wait_for()

    def test_saved_editor_can_collapse_and_reopen(self) -> None:
        from playwright.sync_api import expect

        self.add_older_posts()
        self.page.locator("#desktop-stream-load-more").click()
        expect(self.page.locator("#desktop-post-stream .stream-post")).to_have_count(12)

        self.page.locator("#main-content").evaluate(
            "element => { element.scrollTop = element.scrollHeight; }"
        )
        collapsed = self.page.locator(
            '.stream-post[data-post-slug="alpha"] .stream-post-collapsed'
        )
        collapsed.wait_for(state="visible")
        collapsed.get_by_role("button", name="Reopen editor").click()
        expect(self.editor("alpha").locator("#post-title")).to_have_value("Alpha")


if __name__ == "__main__":
    unittest.main()
