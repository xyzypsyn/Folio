import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.desktop_model import (
    build_published, create_project, list_posts, load_text_post, open_project,
    save_text_post,
)
from src.frontmatter import SourceError
from src.workspaces import initialize_author_project


class DesktopModelTests(unittest.TestCase):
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

    def test_empty_text_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = initialize_author_project(Path(temporary) / "site")
            with self.assertRaisesRegex(SourceError, "cannot be empty"):
                save_text_post(
                    project, slug="empty", title="", summary="",
                    text="  ", published=False,
                )
