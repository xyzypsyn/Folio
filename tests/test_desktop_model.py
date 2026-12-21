import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.desktop_model import (
    build_published, create_post_items, create_project, default_post_slug,
    html_to_plain_text,
    deploy_published, deployment_target,
    list_posts, load_text_post, open_project, save_post_metadata,
    save_rich_text_post, save_text_post,
)
from src.frontmatter import SourceError
from src.site_settings import save_project_settings
from src.workspaces import initialize_author_project


class DesktopModelTests(unittest.TestCase):
    def test_clipboard_html_plain_text_conversion_keeps_readable_structure(self) -> None:
        self.assertEqual(
            html_to_plain_text("<h2>Heading</h2><p>First<br>second</p><ul><li>Item</li></ul>"),
            "Heading\n\nFirst\nsecond\n\nItem",
        )

    def test_rich_text_html_is_sanitized_and_rendered(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            save_rich_text_post(
                project, slug="rich-post", title="Rich", summary="",
                html="<p><strong>Bold</strong><script>alert(1)</script></p>",
                published=False,
            )
            from src.parser import parse_post

            post = parse_post(next((project / "content/posts").glob("*.txt")))
            self.assertIn("<strong>Bold</strong>", post.subitems[0].text_html)
            self.assertNotIn("<script", post.subitems[0].text_html)
            self.assertIn("Bold", load_text_post(project, "rich-post")["desktop_text"])

    def test_new_post_can_start_with_text_and_youtube_items(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            create_post_items(
                project, slug="new-video-post", title="Video post", summary="",
                published=False,
                items=[
                    {"type": "text", "text": "Intro"},
                    {"type": "youtube", "video_id": "abcdefghijk"},
                ],
            )
            post = load_text_post(project, "new-video-post")
            self.assertEqual([item["type"] for item in post["items"]], ["text", "youtube"])
            self.assertIn("Intro", post["desktop_text"])
            self.assertIn("abcdefghijk", post["desktop_text"])

    def test_default_slug_ends_with_utc_date_and_time(self) -> None:
        from datetime import datetime, timezone, timedelta

        moment = datetime(2026, 12, 19, 22, 4, 5, tzinfo=timezone(timedelta(hours=-6)))
        self.assertEqual(default_post_slug("Hello, World!", moment), "hello-world-2026-12-20-04-04-05")
        self.assertEqual(default_post_slug("", moment), "entry-2026-12-20-04-04-05")

    def test_native_editor_can_create_and_open_new_site(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary) / "nested" / "new-site"
            with patch("src.desktop_model.remember_workspace") as remember:
                project = create_project(site)
            self.assertEqual(project, site.resolve())
            self.assertTrue((site / "config.toml").is_file())
            self.assertTrue((site / "templates/index.html.jinja").is_file())
            remember.assert_called_once_with(site.resolve())
            self.assertEqual(list_posts(site), [])

    def test_native_editor_refuses_to_replace_nonempty_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary) / "notes"
            site.mkdir()
            (site / "keep.txt").write_text("keep", encoding="utf-8")
            with patch("src.desktop_model.remember_workspace") as remember:
                with self.assertRaisesRegex(SourceError, "non-empty directory"):
                    create_project(site)
            self.assertEqual((site / "keep.txt").read_text(encoding="utf-8"), "keep")
            remember.assert_not_called()

    def test_native_text_workflow_uses_shared_post_operations(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            with patch("src.desktop_model.remember_workspace"):
                self.assertEqual(open_project(project), project)
            self.assertEqual(list_posts(project), [])
            save_text_post(
                project, slug="first-post", title="First post",
                summary="A summary", text="Original text", published=False,
            )
            rows = list_posts(project)
            self.assertEqual(rows[0]["slug"], "first-post")
            record = load_text_post(project, "first-post")
            self.assertTrue(record["desktop_editable"])
            self.assertEqual(record["desktop_text"], "Original text")
            save_text_post(
                project, slug="first-post", title="First post",
                summary="A summary", text="Updated text", published=True,
                existing=record,
            )
            self.assertEqual(list_posts(project)[0]["status"], "published")
            self.assertTrue(build_published(project).is_file())

    def test_native_read_only_post_shows_all_item_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            with patch("src.desktop_model.remember_workspace"):
                save_text_post(
                    project, slug="mixed-post", title="Mixed", summary="",
                    text="Opening text", published=False,
                )
            from src.authoring import update_post

            record = load_text_post(project, "mixed-post")
            update_post(
                project, slug="mixed-post", title="Mixed", timestamp=record["timestamp"],
                status="draft", summary="", expected_revision=record["_revision"],
                items=[
                    {"type": "text", "text": "Opening text"},
                    {"type": "youtube", "video_id": "abcdefghijk", "title": "Talk"},
                ],
            )
            shown = load_text_post(project, "mixed-post")
            self.assertFalse(shown["desktop_editable"])
            self.assertIn("Opening text", shown["desktop_text"])
            self.assertIn("YouTube: Talk", shown["desktop_text"])
            self.assertIn("abcdefghijk", shown["desktop_text"])
            original_items = shown["items"]
            save_post_metadata(
                project, title="Renamed mixed post", summary="Updated summary",
                published=True, existing=shown,
            )
            updated = load_text_post(project, "mixed-post")
            self.assertEqual(updated["title"], "Renamed mixed post")
            self.assertEqual(updated["summary"], "Updated summary")
            self.assertEqual(updated["status"], "published")
            self.assertEqual(updated["items"], original_items)
            with_video = [
                *updated["items"],
                {"type": "youtube", "videos": [{"video_id": "zyxwvutsrqp"}]},
            ]
            save_post_metadata(
                project, title=updated["title"], summary=updated["summary"],
                published=True, existing=updated, items=with_video,
            )
            self.assertEqual(load_text_post(project, "mixed-post")["items"], with_video)

    def test_empty_text_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            with self.assertRaisesRegex(SourceError, "cannot be empty"):
                save_text_post(
                    project, slug="empty", title="", summary="",
                    text="  ", published=False,
                )

    def test_native_deploy_uses_configured_pages_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            self.assertIsNone(deployment_target(project))
            with self.assertRaisesRegex(SourceError, "Configure a Cloudflare Pages project"):
                deploy_published(project)
            save_project_settings(
                project,
                output="build",
                pages_enabled=True,
                project_name="new-site",
                branch="main",
            )
            self.assertEqual(deployment_target(project), ("new-site", "main"))
            with patch("src.desktop_model.deploy_pages", return_value="Published") as deploy:
                self.assertEqual(deploy_published(project), "Published")
            deploy.assert_called_once_with(project)
