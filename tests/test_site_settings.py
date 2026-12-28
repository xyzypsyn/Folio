import tempfile
import tomllib
import unittest
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.frontmatter import SourceError
from src.site_branding import render_logo_assets, save_logo
from src.site_settings import create_and_configure_pages_project, project_settings, save_project_settings, save_site_dark_mode
from src.site_links import site_social_links


class SiteSettingsTests(unittest.TestCase):
    def test_overlapping_settings_saves_preserve_independent_changes(self) -> None:
        from src import site_settings

        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            first_read = threading.Event()
            release_first = threading.Event()
            second_started = threading.Event()
            second_read = threading.Event()
            original_read = site_settings._read_config_document

            def paused_read(path):
                document = original_read(path)
                if not first_read.is_set():
                    first_read.set()
                    if not release_first.wait(5):
                        raise TimeoutError("Settings save was not released")
                else:
                    second_read.set()
                return document

            def save_title():
                second_started.set()
                return save_project_settings(
                    root, output="build", pages_enabled=False,
                    project_name="", branch="", site_title="Updated title",
                )

            with patch.object(site_settings, "_read_config_document", side_effect=paused_read):
                with ThreadPoolExecutor(max_workers=2) as executor:
                    first = executor.submit(save_site_dark_mode, root, True)
                    try:
                        self.assertTrue(first_read.wait(5))
                        second = executor.submit(save_title)
                        self.assertTrue(second_started.wait(5))
                        self.assertFalse(second_read.wait(0.2))
                    finally:
                        release_first.set()
                    first.result(timeout=5)
                    second.result(timeout=5)
            settings = project_settings(root)
            self.assertTrue(settings["dark_mode"])
            self.assertEqual(settings["site_title"], "Updated title")

    def test_pages_creation_preserves_settings_saved_during_remote_request(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))

            def remote_create(*args):
                save_project_settings(
                    root, output="public", pages_enabled=False,
                    project_name="", branch="", site_title="New title",
                )
                return {"name": "new-site", "production_branch": "main"}

            with patch("src.site_settings.create_pages_project", side_effect=remote_create):
                create_and_configure_pages_project(root, "new-site", "main")
            settings = project_settings(root)
            self.assertEqual(settings["output"], "public")
            self.assertEqual(settings["site_title"], "New title")
            self.assertEqual(settings["project_name"], "new-site")

    def test_new_pages_project_becomes_deployment_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            created = {"name": "new-site", "production_branch": "main", "domain": "new-site.pages.dev"}
            with patch("src.site_settings.create_pages_project", return_value=created) as create:
                result = create_and_configure_pages_project(root, "new-site", "main")
            self.assertEqual(result, created)
            create.assert_called_once_with(root, "new-site", "main")
            settings = project_settings(root)
            self.assertTrue(settings["pages_enabled"])
            self.assertEqual(settings["project_name"], "new-site")
            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["deploy"]["branch"], "main")

    def test_submit_link_is_off_by_default_and_can_be_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            self.assertFalse(project_settings(root)["show_submit_link"])
            saved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                show_submit_link=True,
            )
            self.assertTrue(saved["show_submit_link"])
            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertTrue(config["site"]["show_submit_link"])

    def test_rss_feed_is_off_by_default_and_can_be_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            self.assertFalse(project_settings(root)["rss_enabled"])
            saved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                rss_enabled=True,
            )
            self.assertTrue(saved["rss_enabled"])
            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertTrue(config["site"]["rss_enabled"])

    def test_monospace_font_setting_is_saved_and_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            self.assertFalse(project_settings(root)["monospace_font"])
            saved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                monospace_font=True,
            )
            self.assertTrue(saved["monospace_font"])
            self.assertTrue(tomllib.loads((root / "config.toml").read_text())["site"]["monospace_font"])
            preserved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
            )
            self.assertTrue(preserved["monospace_font"])

    def test_logo_generates_header_image_and_icons(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            original = Image.new("RGB", (1800, 900), "red")
            upload = io.BytesIO()
            original.save(upload, format="JPEG")
            upload.seek(0)
            save_logo(root, upload)
            output = root / "build"
            output.mkdir()
            self.assertTrue(render_logo_assets(root, output))
            with Image.open(output / "logo.webp") as logo:
                self.assertEqual(logo.size, (512, 256))
            with Image.open(output / "favicon.ico") as icon:
                self.assertIn(icon.size, {(16, 16), (32, 32), (48, 48)})
            self.assertTrue((output / "favicon.png").is_file())
            self.assertTrue((output / "apple-touch-icon.png").is_file())
            self.assertTrue(project_settings(root)["has_logo"])

    def make_project(self, root: Path) -> Path:
        (root / "config.toml").write_text(
            """[site]
title = "Test journal"

[paths]
posts = "content/posts"
media = "content/media/vv"
media_manifest = "content/media/manifest.json"
templates = "templates"
static = "static"
output = "build"
""",
            encoding="utf-8",
        )
        return root

    def test_saves_output_and_cloudflare_target_to_project_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))

            settings = save_project_settings(
                root,
                output="dist/site",
                pages_enabled=True,
                project_name="f21p",
                branch="main",
                site_title="A New Journal",
                email="hello@example.test",
                phone="+1 555 010 1234",
                social_links={"instagram": "https://instagram.com/example", "x": "https://x.com/example"},
            )

            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["paths"]["output"], "dist/site")
            self.assertEqual(config["site"]["title"], "A New Journal")
            self.assertEqual(config["site"]["email"], "hello@example.test")
            self.assertEqual(config["site"]["phone"], "+1 555 010 1234")
            self.assertEqual(config["site"]["social"]["instagram"], "https://instagram.com/example")
            self.assertEqual(settings["social_links"]["x"], "@example")
            self.assertEqual(
                config["deploy"],
                {
                    "provider": "cloudflare_pages",
                    "project_name": "f21p",
                    "branch": "main",
                },
            )
            self.assertEqual(settings["project_name"], "f21p")
            self.assertEqual(settings["site_title"], "A New Journal")
            self.assertEqual(settings["email"], "hello@example.test")
            self.assertEqual(settings["phone"], "+1 555 010 1234")
            self.assertTrue(settings["pages_enabled"])

    def test_filename_label_suggestions_default_on_and_can_be_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            self.assertTrue(project_settings(root)["suggest_filename_labels"])
            self.assertFalse(project_settings(root)["use_image_filename_as_alt"])

            saved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                suggest_filename_labels=False,
                use_image_filename_as_alt=True,
            )

            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertFalse(saved["suggest_filename_labels"])
            self.assertFalse(config["authoring"]["suggest_filename_labels"])
            self.assertTrue(saved["use_image_filename_as_alt"])
            self.assertTrue(config["authoring"]["use_image_filename_as_alt"])

    def test_social_handles_expand_to_profile_urls_and_website_stays_a_url(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            handles = {
                "website": "https://example.test/about",
                "instagram": "@writer.name",
                "x": "@writer_name",
                "youtube": "@writer_channel",
                "discord": "https://discord.gg/example",
                "substack": "writer-publication",
            }
            saved = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                social_links=handles,
            )
            links = site_social_links(tomllib.loads((root / "config.toml").read_text())["site"])
            self.assertEqual(saved["social_links"]["website"], "https://example.test/about")
            self.assertEqual(saved["social_links"]["instagram"], "@writer.name")
            self.assertEqual(
                {link["key"]: link["url"] for link in links},
                {
                    "website": "https://example.test/about",
                    "instagram": "https://www.instagram.com/writer.name/",
                    "x": "https://x.com/writer_name",
                    "youtube": "https://www.youtube.com/@writer_channel",
                    "discord": "https://discord.gg/example",
                    "substack": "https://writer-publication.substack.com",
                },
            )

    def test_legacy_social_urls_remain_readable_and_substack_shows_fixed_at(self) -> None:
        from src.site_links import social_setting_value
        self.assertEqual(social_setting_value("instagram", "https://instagram.com/writer"), "@writer")
        self.assertEqual(social_setting_value("substack", "writer.substack.com"), "@writer")

    def test_discord_accepts_server_invites_only(self) -> None:
        invite = site_social_links({"social": {"discord": "invite-code"}})
        self.assertEqual(invite[0]["url"], "https://discord.gg/invite-code")
        invite_url = site_social_links({"social": {"discord": "https://discord.com/invite/example"}})
        self.assertEqual(invite_url[0]["url"], "https://discord.com/invite/example")
        for value in ("@writer", "https://discord.com/users/123", "https://discord.gg/"):
            with self.subTest(value=value), self.assertRaisesRegex(SourceError, "server invite"):
                site_social_links({"social": {"discord": value}})

    def test_rejects_unsafe_social_url_without_changing_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            original = (root / "config.toml").read_bytes()
            with self.assertRaisesRegex(SourceError, "@ handle"):
                save_project_settings(
                    root, output="build", pages_enabled=False, project_name="", branch="",
                    social_links={"instagram": "javascript:alert(1)"},
                )
            self.assertEqual((root / "config.toml").read_bytes(), original)

    def test_disabling_pages_removes_only_cloudflare_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            save_project_settings(
                root,
                output="release",
                pages_enabled=True,
                project_name="f21p",
                branch="main",
            )

            settings = save_project_settings(
                root,
                output="release",
                pages_enabled=False,
                project_name="",
                branch="",
            )

            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertNotIn("deploy", config)
            self.assertFalse(settings["pages_enabled"])
            self.assertEqual(settings["output"], "release")

    def test_rejects_output_overlapping_site_sources_without_saving(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            original = (root / "config.toml").read_text(encoding="utf-8")

            with self.assertRaisesRegex(SourceError, "must not overlap paths.posts"):
                save_project_settings(
                    root,
                    output="content",
                    pages_enabled=False,
                    project_name="",
                    branch="",
                )

            self.assertEqual(
                (root / "config.toml").read_text(encoding="utf-8"),
                original,
            )
            self.assertEqual(project_settings(root)["output"], "build")
            self.assertFalse(project_settings(root)["dark_mode"])

    def test_saves_and_validates_site_dark_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))

            self.assertFalse(project_settings(root)["dark_mode"])
            enabled = save_site_dark_mode(root, True)
            self.assertTrue(enabled["dark_mode"])
            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertTrue(config["site"]["dark_mode"])

            # Saving other settings without dark_mode preserves the theme toggle.
            preserved = save_project_settings(
                root,
                output="dist",
                pages_enabled=False,
                project_name="",
                branch="",
            )
            self.assertTrue(preserved["dark_mode"])

            disabled = save_site_dark_mode(root, False)
            self.assertFalse(disabled["dark_mode"])

    def test_blank_contact_settings_remove_top_bar_links(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_project(Path(temporary))
            save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                email="hello@example.test",
                phone="555-0100",
            )

            settings = save_project_settings(
                root,
                output="build",
                pages_enabled=False,
                project_name="",
                branch="",
                email="",
                phone="",
            )

            config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
            self.assertNotIn("email", config["site"])
            self.assertNotIn("phone", config["site"])
            self.assertEqual(settings["email"], "")
            self.assertEqual(settings["phone"], "")


if __name__ == "__main__":
    unittest.main()
