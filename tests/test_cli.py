import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

from src.cli import author_main, create_post, main
from src.authoring import (
    create_post as create_authored_post,
    get_post_history,
    get_post_record,
    update_post,
)
from src.frontmatter import SourceError
from src.parser import parse_post


class AddPostTests(unittest.TestCase):
    def test_desktop_command_opens_native_editor(self) -> None:
        root = Path("/tmp/folio-desktop-test-site")
        with (
            patch("src.cli.select_author_project", return_value=root),
            patch("src.desktop.run_desktop", return_value=0) as desktop,
        ):
            self.assertEqual(
                author_main(["desktop", "--project-dir", str(root)]), 0
            )
        desktop.assert_called_once_with(root)

    def test_running_generator_without_arguments_prints_usage(self) -> None:
        output = StringIO()
        with (
            patch("src.cli.sys.argv", ["generator"]),
            redirect_stdout(output),
        ):
            result = main([])

        self.assertEqual(result, 0)
        self.assertIn("Usage: generator [--help] <command> [<args>]", output.getvalue())
        self.assertIn("Most common commands:", output.getvalue())
        self.assertIn("USER_GUIDE.md", output.getvalue())

    def test_running_author_without_arguments_uses_cli_menu(self) -> None:
        root = Path("/tmp/author-test-site")
        with (
            patch("src.cli.sys.stdin") as stdin,
            patch("src.cli.select_author_project", return_value=root),
            patch("src.cli.workspace_state_path"),
            patch("src.cli.run_cli_menu", return_value=0) as run_menu,
        ):
            stdin.isatty.return_value = True
            result = author_main([])

        self.assertEqual(result, 0)
        run_menu.assert_called_once_with(root)

    def test_clean_removes_configured_output_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_dir = root / "release/site"
            output_dir.mkdir(parents=True)
            (output_dir / "index.html").write_text("built", encoding="utf-8")
            preview_dir = root / ".author-preview"
            preview_dir.mkdir()
            (preview_dir / "index.html").write_text("preview", encoding="utf-8")
            (root / "config.toml").write_text(
                '[paths]\noutput = "release/site"\n',
                encoding="utf-8",
            )
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
            ):
                result = author_main(["clean", "--project-dir", str(root)])

            self.assertEqual(result, 0)
            self.assertFalse(output_dir.exists())
            self.assertFalse(preview_dir.exists())

    def test_cli_deploy_uses_selected_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                patch("src.cli.deploy_pages", return_value="Deployment complete") as deploy,
                redirect_stdout(output),
            ):
                result = author_main(["deploy", "--project-dir", str(root)])

            self.assertEqual(result, 0)
            deploy.assert_called_once_with(root)
            self.assertIn("Deployment complete", output.getvalue())

    def test_cli_creates_pages_project_for_selected_site(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = StringIO()
            project = {"name": "new-site", "production_branch": "main", "domain": "new-site.pages.dev"}
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                patch("src.cli.create_and_configure_pages_project", return_value=project) as create,
                redirect_stdout(output),
            ):
                result = author_main(["pages-create", "new-site", "--project-dir", str(root)])
            self.assertEqual(result, 0)
            create.assert_called_once_with(root, "new-site", "main")
            self.assertIn("https://new-site.pages.dev", output.getvalue())

    def test_cli_creates_full_post_from_yaml_with_relative_media(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "cover.png").write_bytes(b"synthetic image")
            record = root / "new-post.yaml"
            record.write_text(
                """title: Full CLI post
slug: full-cli-post
timestamp: "2026-12-16T12:00:00Z"
status: draft
summary: All item types are representable.
items:
  - type: text
    text: First item.
  - type: gallery
    media:
      - path: cover.png
        alt: Cover
  - type: youtube
    video_id: abcdefghijk
""",
                encoding="utf-8",
            )
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
            ):
                result = author_main(
                    ["add-post", "--file", str(record), "--project-dir", str(root)]
                )

            self.assertEqual(result, 0)
            post = parse_post(next((root / "content/posts").glob("*.txt")))
            self.assertEqual(
                [item.kind for item in post.subitems],
                ["text", "gallery", "youtube"],
            )
            self.assertEqual(post.subitems[1].media[0].filename, "00001.png")

    def test_cli_exports_and_updates_a_structured_post(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            create_authored_post(
                root,
                title="Before",
                slug="cli-edit",
                timestamp="2026-12-16T12:00:00Z",
                items=[{"type": "text", "text": "Before text."}],
            )
            edited_file = root / "edited.yaml"
            edited_record = get_post_record(root, "cli-edit")
            edited_record.update(
                title="After",
                timestamp="2026-12-16T13:00:00Z",
                status="published",
                summary="Revised from the CLI.",
                items=[{"type": "text", "text": "After text."}],
            )
            edited_file.write_text(
                yaml.safe_dump(edited_record, sort_keys=False),
                encoding="utf-8",
            )
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                redirect_stdout(output),
            ):
                exported = author_main(["export", "cli-edit", "--project-dir", str(root)])
                updated = author_main(
                    [
                        "edit",
                        "cli-edit",
                        "--file",
                        str(edited_file),
                        "--project-dir",
                        str(root),
                    ]
                )

            self.assertEqual(exported, 0)
            self.assertIn("title: Before", output.getvalue())
            self.assertEqual(updated, 0)
            self.assertIn("Updated", output.getvalue())
            edited = parse_post(next((root / "content/posts").glob("*.txt")))
            self.assertEqual(edited.title, "After")
            self.assertEqual(edited.status, "published")
            self.assertEqual(edited.summary, "Revised from the CLI.")

    def test_create_post_writes_structured_text_record(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            destination = create_post(
                root,
                title="A new entry",
                slug="a-new-entry",
                post_date="2026-12-16",
                status="draft",
                summary="A summary.",
                text="Imported **text**.",
                item_title="Imported text",
            )

            source = destination.read_text(encoding="utf-8")
            self.assertTrue(destination.name.endswith("-a-new-entry.txt"))
            self.assertIn("title: A new entry", source)
            self.assertIn("type: text", source)
            self.assertIn("text: Imported **text**.", source)

    def test_author_help_lists_commands(self) -> None:
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as raised:
            author_main(["--help"])

        self.assertEqual(raised.exception.code, 0)
        self.assertIn("serve", output.getvalue())
        self.assertIn("setup", output.getvalue())
        self.assertIn("build", output.getvalue())
        self.assertIn("clean", output.getvalue())
        self.assertIn("deploy", output.getvalue())
        self.assertIn("list", output.getvalue())
        self.assertIn("export", output.getvalue())
        self.assertIn("edit", output.getvalue())
        self.assertIn("history", output.getvalue())
        self.assertIn("restore", output.getvalue())
        self.assertIn("preview", output.getvalue())
        self.assertIn("add-post", output.getvalue())

    def test_empty_site_help_explains_normal_deploy_rebuild(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                author_main(["empty-site", "--help"])

        self.assertEqual(raised.exception.code, 0)
        help_text = " ".join(output.getvalue().split())
        self.assertIn("A later normal Deploy rebuilds from project files", help_text)
        self.assertIn("uploads retained Published posts", help_text)

    def test_create_post_rejects_duplicate_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            kwargs = {
                "title": "A new entry",
                "slug": "a-new-entry",
                "post_date": "2026-12-16",
                "status": "draft",
                "summary": "",
                "text": "Text.",
                "item_title": "Text",
            }
            create_post(root, **kwargs)
            with self.assertRaises(SourceError):
                create_post(root, **kwargs)

    def test_author_command_targets_selected_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            (root / "templates").mkdir()
            (root / "templates" / "index.html.jinja").touch()
            (root / "templates" / "author.html.jinja").touch()
            (root / "authoring_static").mkdir()
            (root / "static").mkdir()
            (root / "config.toml").write_text(
                """[paths]
posts = "content/posts"
media = "content/media/vv"
media_manifest = "content/media/manifest.json"
templates = "templates"
static = "static"
output = "build"
""",
                encoding="utf-8",
            )
            (root / "content/media/manifest.json").write_text(
                '{"assets": []}', encoding="utf-8"
            )
            state_path = root / "settings" / "state.json"

            with (
                patch("src.cli.workspace_state_path", return_value=state_path),
                patch("src.webapp.run_authoring_app") as run_app,
            ):
                result = author_main(
                    ["--project-dir", str(root), "--port", "8766", "--gui"]
                )

            self.assertEqual(result, 0)
            run_app.assert_called_once_with(root, port=8766)
            self.assertTrue(state_path.is_file())

    def test_author_build_command_uses_project_directory_after_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                patch("src.cli.build", return_value=(2, 1)) as build_site,
            ):
                result = author_main(["build", "--project-dir", str(root)])

        self.assertEqual(result, 0)
        build_site.assert_called_once_with(root)

    def test_cli_delete_requires_confirmation_removes_post_without_building(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = create_authored_post(
                root,
                title="Delete from CLI",
                slug="delete-from-cli",
                timestamp="2026-12-16T12:00:00Z",
                status="draft",
                items=[{"type": "text", "text": "Remove this post."}],
            )
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                patch("src.cli.build") as build_site,
                redirect_stdout(output),
            ):
                result = author_main(
                    ["delete", "delete-from-cli", "--yes", "--project-dir", str(root)]
                )

        self.assertEqual(result, 0)
        self.assertFalse(source.exists())
        self.assertIn("Run `folio build` to update published output", output.getvalue())
        build_site.assert_not_called()

    def test_cli_empty_site_requires_confirmation_and_passes_keep_data(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                patch(
                    "src.cli.clear_site",
                    return_value={"output": str(root / "build"), "kept_data": True},
                ) as clear,
                redirect_stdout(output),
            ):
                result = author_main(
                    [
                        "empty-site",
                        "--keep-data",
                        "--message",
                        "Temporarily offline",
                        "--yes",
                        "--project-dir",
                        str(root),
                    ]
                )

        self.assertEqual(result, 0)
        clear.assert_called_once_with(
            root,
            keep_data=True,
            message="Temporarily offline",
        )
        self.assertIn("Source posts, media, and revisions were kept", output.getvalue())

    def test_author_list_filters_posts_and_preview_includes_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "config.toml").write_text(
                '[paths]\nposts = "content/posts"\n',
                encoding="utf-8",
            )
            create_authored_post(
                root,
                title="A searchable draft",
                slug="searchable-draft",
                timestamp="2026-12-16T12:00:00Z",
                status="draft",
                items=[{"type": "text", "text": "Draft text."}],
            )
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                redirect_stdout(output),
            ):
                listed = author_main(
                    ["list", "--status", "draft", "--search", "searchable"]
                )
                with patch("src.cli.build", return_value=(1, 1)) as build_site:
                    previewed = author_main(["preview"])

        self.assertEqual(listed, 0)
        self.assertIn("searchable-draft", output.getvalue())
        self.assertEqual(previewed, 0)
        build_site.assert_called_once_with(root, include_drafts=True)

    def test_cli_lists_and_restores_post_revisions(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            create_authored_post(
                root,
                title="Before",
                slug="restore-cli",
                post_date="2026-12-16",
                items=[{"type": "text", "text": "Original."}],
            )
            update_post(
                root,
                slug="restore-cli",
                title="After",
                timestamp="2026-12-16T00:00:00Z",
                status="draft",
                summary="",
                items=[{"type": "text", "text": "Changed."}],
            )
            revision = get_post_history(root, "restore-cli")[0]["revision"]
            output = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                redirect_stdout(output),
            ):
                listed = author_main(["history", "restore-cli"])
                restored = author_main(
                    ["restore", "restore-cli", revision, "--yes"]
                )

            self.assertEqual(listed, 0)
            self.assertIn(revision, output.getvalue())
            self.assertEqual(restored, 0)
            self.assertIn("previous state saved", output.getvalue())
            current = parse_post(next((root / "content/posts").glob("*.txt")))
            self.assertEqual(current.title, "Before")

    def test_cli_media_audit_reports_without_modifying_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media_dir = root / "content/media/vv"
            media_dir.mkdir(parents=True)
            (root / "content/posts").mkdir(parents=True)
            (root / "config.toml").write_text(
                '[paths]\nposts = "content/posts"\n'
                'media = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n',
                encoding="utf-8",
            )
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}',
                encoding="utf-8",
            )
            orphan = media_dir / "00001.png"
            orphan.write_bytes(b"synthetic image")
            errors = StringIO()
            with (
                patch("src.cli.select_author_project", return_value=root),
                patch("src.cli.workspace_state_path"),
                redirect_stderr(errors),
            ):
                result = author_main(["media-audit"])

            self.assertEqual(result, 1)
            self.assertIn("unregistered-file", errors.getvalue())
            self.assertTrue(orphan.is_file())


if __name__ == "__main__":
    unittest.main()
