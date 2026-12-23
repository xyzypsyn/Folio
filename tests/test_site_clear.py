import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jinja2 import TemplateSyntaxError

from src.frontmatter import SourceError
from src.site_clear import clear_site


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ClearSiteTests(unittest.TestCase):
    @staticmethod
    def output_snapshot(output: Path) -> dict[str, bytes]:
        return {
            path.relative_to(output).as_posix(): path.read_bytes()
            for path in output.rglob("*")
            if path.is_file()
        }

    def make_project(self, root: Path) -> None:
        (root / "content/posts").mkdir(parents=True)
        (root / "content/media/vv").mkdir(parents=True)
        (root / "content/media/manifest.json").write_text(
            '{"assets": [], "last_allocated_id": 14}\n', encoding="utf-8"
        )
        (root / "config.toml").write_text(
            '[site]\ntitle = "Test journal"\nlanguage = "en"\n'
            '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
            'media_manifest = "content/media/manifest.json"\n'
            'templates = "templates"\nstatic = "static"\noutput = "build"\n'
            '[build]\nsync_program_assets = false\n',
            encoding="utf-8",
        )
        shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
        shutil.copytree(PROJECT_ROOT / "static", root / "static")

    def test_keep_data_renders_empty_index_with_escaped_message(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            source = root / "content/posts/old-post.txt"
            source.write_text("Source post remains", encoding="utf-8")
            (root / "content/media/vv/00015.png").write_bytes(b"image")
            (root / "build").mkdir()
            (root / "build/old-asset.txt").write_text("previous output", encoding="utf-8")

            result = clear_site(
                root,
                keep_data=True,
                message="<Site paused>",
            )

            page = (root / "build/index.html").read_text(encoding="utf-8")
            self.assertIn("&lt;Site paused&gt;", page)
            self.assertNotIn("Source post remains", page)
            self.assertFalse((root / "build/old-asset.txt").exists())
            self.assertTrue(source.is_file())
            self.assertTrue((root / "content/media/vv/00015.png").is_file())
            self.assertTrue(result["kept_data"])

    def test_refusing_symlink_before_manifest_staging_keeps_original_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            (root / "content/posts/old-post.txt").write_text(
                "Source post remains", encoding="utf-8"
            )
            manifest_path = root / "content/media/manifest.json"
            original_manifest = manifest_path.read_bytes()
            outside_file = root / "outside.bin"
            outside_file.write_bytes(b"outside project content")
            (root / "content/media/vv/00015.bin").symlink_to(outside_file)

            with self.assertRaisesRegex(SourceError, "refusing to stage a symbolic link"):
                clear_site(root, keep_data=False)

            self.assertEqual(manifest_path.read_bytes(), original_manifest)
            self.assertEqual(
                (root / "content/posts/old-post.txt").read_text(encoding="utf-8"),
                "Source post remains",
            )
            self.assertEqual(outside_file.read_bytes(), b"outside project content")

    def test_manifest_staging_error_restores_already_staged_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            source = root / "content/posts/old-post.txt"
            source.write_text("Source post remains", encoding="utf-8")
            manifest_path = root / "content/media/manifest.json"
            original_manifest = manifest_path.read_bytes()
            original_rename = Path.rename

            def refuse_manifest_staging(path: Path, target: Path):
                if path == manifest_path:
                    raise PermissionError("controlled manifest staging failure")
                return original_rename(path, target)

            with patch.object(
                Path,
                "rename",
                refuse_manifest_staging,
            ):
                with self.assertRaisesRegex(
                    PermissionError,
                    "controlled manifest staging failure",
                ):
                    clear_site(root, keep_data=False)

            self.assertEqual(manifest_path.read_bytes(), original_manifest)
            self.assertEqual(source.read_text(encoding="utf-8"), "Source post remains")
            self.assertFalse(list(root.rglob(".folio-clear-staging-*")))

    def test_default_clear_deletes_source_data_and_preserves_manifest_counter(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            (root / "content/posts/old-post.txt").write_text("not parsed", encoding="utf-8")
            (root / "content/media/vv/00015.png").write_bytes(b"image")
            history = root / ".author-history/revision-one"
            history.mkdir(parents=True)
            (history / "snapshot.txt").write_text("old post", encoding="utf-8")

            result = clear_site(root, keep_data=False, message="Site cleared")

            self.assertFalse((root / "content/posts/old-post.txt").exists())
            self.assertFalse((root / "content/media/vv/00015.png").exists())
            self.assertFalse((root / ".author-history").exists())
            manifest = json.loads((root / "content/media/manifest.json").read_text())
            self.assertEqual(manifest["assets"], [])
            self.assertEqual(manifest["last_allocated_id"], 14)
            self.assertIn("Site cleared", (root / "build/index.html").read_text())
            self.assertEqual(result["kept_data"], False)
            self.assertFalse(list(root.rglob(".folio-clear-staging-*")))

    def test_failed_empty_build_restores_source_files_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            clear_site(root, keep_data=True)
            old_output = self.output_snapshot(root / "build")
            source = root / "content/posts/old-post.txt"
            source.write_text("Source post remains", encoding="utf-8")
            media = root / "content/media/vv/00015.png"
            media.write_bytes(b"original media bytes")
            history_file = root / ".author-history/revision-one/snapshot.txt"
            history_file.parent.mkdir(parents=True)
            history_file.write_text("Original revision", encoding="utf-8")
            manifest_path = root / "content/media/manifest.json"
            original_manifest = manifest_path.read_bytes()
            (root / "templates/index.html.jinja").write_text(
                "{% if %}", encoding="utf-8"
            )

            with self.assertRaises(TemplateSyntaxError):
                clear_site(root, keep_data=False)

            self.assertEqual(source.read_text(encoding="utf-8"), "Source post remains")
            self.assertEqual(media.read_bytes(), b"original media bytes")
            self.assertEqual(history_file.read_text(encoding="utf-8"), "Original revision")
            self.assertEqual(manifest_path.read_bytes(), original_manifest)
            self.assertEqual(self.output_snapshot(root / "build"), old_output)
            self.assertFalse(list(root.rglob(".folio-clear-staging-*")))

    def test_failed_restoration_preserves_recovery_copy_and_reports_location(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            source = root / "content/posts/old-post.txt"
            source.write_text("Recover this post", encoding="utf-8")
            original_rename = Path.rename
            restore_failed = False

            def refuse_post_restoration(path: Path, target: Path):
                nonlocal restore_failed
                if (
                    path.parent.name.startswith(".folio-clear-staging-")
                    and Path(target) == source
                    and not restore_failed
                ):
                    restore_failed = True
                    raise PermissionError("controlled post restoration failure")
                return original_rename(path, target)

            with (
                patch("src.site_clear.build", side_effect=OSError("empty build failed")),
                patch.object(Path, "rename", refuse_post_restoration),
            ):
                with self.assertRaisesRegex(
                    SourceError,
                    "Staged recovery data may remain at .*folio-clear-staging",
                ) as raised:
                    clear_site(root, keep_data=False)

            self.assertTrue(restore_failed)
            self.assertTrue((root / "content/media/manifest.json").is_file())
            recovery_directories = list(root.rglob(".folio-clear-staging-*"))
            self.assertEqual(len(recovery_directories), 1)
            self.assertIn(str(recovery_directories[0]), str(raised.exception))
            recovered = [
                path
                for path in recovery_directories[0].iterdir()
                if path.is_file()
            ]
            self.assertEqual(len(recovered), 1)
            self.assertEqual(recovered[0].read_text(encoding="utf-8"), "Recover this post")


if __name__ == "__main__":
    unittest.main()
