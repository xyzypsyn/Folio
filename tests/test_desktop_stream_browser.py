"""Optional Chromium regression checks for live desktop stream editors.

Run with Playwright installed and FOLIO_TEST_CHROMIUM set to a browser binary.
Playwright is intentionally not an application dependency.
"""
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.authoring import audit_media, create_post, get_post_record
from src.image_import import SUPPORTED_UPLOAD_EXTENSIONS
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
        from playwright.sync_api import expect

        expect(
            self.page.locator(
                '.stream-post[data-post-slug="beta"] .stream-post-save-state'
            )
        ).to_have_text("Unsaved changes")

    def editor(self, slug: str):
        return self.page.frame_locator(
            f'.stream-post[data-post-slug="{slug}"] iframe'
        )

    def assert_beta_edit_preserved(self) -> None:
        from playwright.sync_api import expect

        expect(self.editor("beta").locator("#post-title")).to_have_value(
            "Beta unsaved revision"
        )
        expect(
            self.page.locator(
                '.stream-post[data-post-slug="beta"] .stream-post-save-state'
            )
        ).to_have_text("Unsaved changes")

    def test_new_post_keeps_unsaved_neighbor(self) -> None:
        self.page.locator("#desktop-new-post").click()
        self.page.locator('.stream-post[data-new="true"]').wait_for()
        self.assert_beta_edit_preserved()

    def test_markdown_preview_hides_source_editor(self) -> None:
        from playwright.sync_api import expect

        self.page.locator("#desktop-new-post").click()
        editor = self.page.frame_locator('.stream-post[data-new="true"] iframe')
        editor.locator('[data-add="text"]').click()
        source = editor.locator('textarea[data-role="markdown-source"]')
        source.fill("## Preview heading\n\nRendered text.")
        with self.page.expect_response("**/api/markdown-preview") as rendered:
            editor.get_by_role("button", name="Preview").click()
        self.assertTrue(rendered.value.ok, rendered.value.status)
        expect(source).to_be_hidden()
        expect(editor.locator(".markdown-live-preview h2")).to_have_text(
            "Preview heading"
        )

    def test_project_path_chip_does_not_wrap_or_overflow(self) -> None:
        page = self.browser.new_page(viewport={"width": 850, "height": 620})
        self.addCleanup(page.close)
        page.goto(self.server.url + "settings?desktop=1")
        chip = page.locator(".workspace-meta .meta-chip")
        chip.wait_for()
        metrics = chip.evaluate(
            """element => {
              const code = element.querySelector('code');
              const rect = element.getBoundingClientRect();
              return {
                whiteSpace: getComputedStyle(element).whiteSpace,
                codeOverflow: getComputedStyle(code).textOverflow,
                right: rect.right,
                viewport: document.documentElement.clientWidth,
                title: element.title,
              };
            }"""
        )
        self.assertEqual(metrics["whiteSpace"], "nowrap")
        self.assertEqual(metrics["codeOverflow"], "ellipsis")
        self.assertLessEqual(metrics["right"], metrics["viewport"])
        self.assertIn("Project directory:", metrics["title"])

    def test_gallery_picker_matches_installed_dng_capability(self) -> None:
        editor = self.editor("alpha")
        editor.locator('[data-add="gallery"]').click()
        gallery = editor.locator('.item-card[data-kind="gallery"]')
        supports_dng = ".dng" in SUPPORTED_UPLOAD_EXTENSIONS
        accepted = gallery.locator('input[type="file"]').get_attribute("accept")
        hint = gallery.locator(".hint").inner_text()
        self.assertEqual(".dng" in accepted.split(","), supports_dng)
        self.assertEqual("DNG" in hint, supports_dng)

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
        expect(
            self.page.locator(
                '.stream-post[data-post-slug="beta"] .stream-post-save-state'
            )
        ).to_have_text("Unsaved changes")

    def test_successive_mixed_media_saves_reuse_uploaded_ids(self) -> None:
        alpha = self.editor("alpha")
        alpha.locator('[data-add="gallery"]').click()
        from PIL import Image

        image_buffer = io.BytesIO()
        Image.new("RGB", (3, 3), "purple").save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()
        alpha.locator(
            '.item-card[data-kind="gallery"] input[type="file"]'
        ).set_input_files(
            [
                {"name": "first.png", "mimeType": "image/png", "buffer": image_bytes},
                {"name": "second.png", "mimeType": "image/png", "buffer": image_bytes},
            ]
        )

        alpha.locator('[data-add="audio"]').click()
        audio_block = alpha.locator('.item-card[data-kind="audio"]')
        audio_block.locator('input[type="file"]').set_input_files(
            [
                {"name": "one.mp3", "mimeType": "audio/mpeg", "buffer": b"ID3 one"},
                {"name": "two.mp3", "mimeType": "audio/mpeg", "buffer": b"ID3 two"},
            ]
        )
        audio_block.locator(".audio-file-label").nth(0).fill("First track")
        second_audio_block = alpha.locator('.item-card[data-kind="audio"]').nth(1)
        second_audio_block.locator(".audio-file-label").fill("Second track")

        alpha.locator('[data-add="document"]').click()
        alpha.locator(
            '.item-card[data-kind="document"] input[type="file"]'
        ).set_input_files(
            {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"A document"}
        )

        with self.page.expect_response("**/api/posts/alpha") as first_save:
            alpha.locator("[data-save-post]").first.click()
        self.assertTrue(first_save.value.ok, first_save.value.status)
        saved_items = get_post_record(self.root, "alpha")["items"]
        self.assertEqual(len(saved_items[1]["media"]), 2)
        self.assertEqual(saved_items[2]["type"], "audio")
        self.assertEqual(saved_items[3]["type"], "audio")
        self.assertEqual(len(saved_items[2]["media"]), 1)
        self.assertEqual(len(saved_items[3]["media"]), 1)
        self.assertEqual(
            [saved_items[2]["media"][0].get("title"), saved_items[3]["media"][0].get("title")],
            ["First track", "Second track"],
        )

        alpha.locator("#post-title").fill("Alpha media title edit")
        with self.page.expect_response("**/api/posts/alpha") as second_save:
            alpha.locator("[data-save-post]").first.click()
        self.assertTrue(second_save.value.ok, second_save.value.status)
        self.assertEqual(
            get_post_record(self.root, "alpha")["title"], "Alpha media title edit"
        )
        manifest = self.root / "content/media/manifest.json"
        assets = json.loads(manifest.read_text(encoding="utf-8"))["assets"]
        self.assertEqual(len(assets), 5)
        self.assertEqual(
            [int(asset["file"].split(".", 1)[0]) for asset in assets],
            [1, 2, 3, 4, 5],
        )
        self.assertEqual(audit_media(self.root), [])

    def test_successive_mp3_selections_create_one_audio_item_per_file(self) -> None:
        alpha = self.editor("alpha")
        alpha.locator('[data-add="audio"]').click()
        audio_blocks = alpha.locator('.item-card[data-kind="audio"]')
        audio_blocks.nth(0).locator('input[type="file"]').set_input_files(
            {"name": "first.mp3", "mimeType": "audio/mpeg", "buffer": b"ID3 first"}
        )
        audio_blocks.nth(0).locator('input[type="file"]').set_input_files(
            {"name": "second.mp3", "mimeType": "audio/mpeg", "buffer": b"ID3 second"}
        )
        self.assertEqual(audio_blocks.count(), 2)
        self.assertEqual(
            [block.locator(".audio-file-label").count() for block in audio_blocks.all()],
            [1, 1],
        )

        with self.page.expect_response("**/api/posts/alpha") as saved:
            alpha.locator("[data-save-post]").first.click()
        self.assertTrue(saved.value.ok, saved.value.status)
        items = get_post_record(self.root, "alpha")["items"]
        audio_items = [item for item in items if item["type"] == "audio"]
        self.assertEqual(len(audio_items), 2)
        self.assertEqual([len(item["media"]) for item in audio_items], [1, 1])

    def test_edits_during_save_stay_dirty_and_ctrl_s_does_not_overlap(self) -> None:
        from src import webapp

        alpha = self.editor("alpha")
        entered = threading.Event()
        release = threading.Event()
        calls = []
        original_update = webapp.update_post

        def delayed_update(*args, **kwargs):
            calls.append(None)
            entered.set()
            if not release.wait(5):
                raise TimeoutError("Browser save test synchronization timed out")
            return original_update(*args, **kwargs)

        with patch("src.webapp.update_post", side_effect=delayed_update):
            alpha.locator("#post-title").fill("Submitted title")
            with self.page.expect_response("**/api/posts/alpha") as first_save:
                alpha.locator("[data-save-post]").first.click()
                try:
                    self.assertTrue(entered.wait(3), "save request did not reach the server")
                    alpha.locator("#post-title").fill("Typed during save")
                    alpha.locator("#post-title").press("Control+s")
                    self.assertEqual(len(calls), 1, "Ctrl+S started an overlapping save")
                finally:
                    release.set()
            self.assertTrue(first_save.value.ok, first_save.value.status)

        self.assertEqual(alpha.locator("#post-title").input_value(), "Typed during save")
        from playwright.sync_api import expect

        expect(
            self.page.locator(
                '.stream-post[data-post-slug="alpha"] .stream-post-save-state'
            )
        ).to_have_text("Unsaved changes")
        self.assertEqual(get_post_record(self.root, "alpha")["title"], "Submitted title")

    def add_older_posts(self) -> None:
        from playwright.sync_api import expect

        beta = self.editor("beta")
        with self.page.expect_response("**/api/posts/beta") as beta_saved:
            beta.locator("[data-save-post]").first.click()
        self.assertTrue(beta_saved.value.ok, beta_saved.value.status)
        from playwright.sync_api import expect

        expect(
            self.page.locator(
                '.stream-post[data-post-slug="beta"] .stream-post-save-state'
            )
        ).to_have_text("Saved")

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
        self.page.locator(
            '.stream-post[data-post-slug="alpha"] .stream-post-collapsed'
        ).wait_for(state="visible")
        self.page.locator("#main-content").evaluate(
            "element => { element.scrollTop = 0; }"
        )
        expect(self.editor("alpha").locator("#post-title")).to_have_value("Alpha")


if __name__ == "__main__":
    unittest.main()
