import json
import tempfile
import unittest
from pathlib import Path

from src.frontmatter import SourceError
from src.workspaces import (
    APPLICATION_ROOT,
    initialize_author_project,
    select_author_project,
)


def make_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "content/posts").mkdir(parents=True)
    (root / "content/media/vv").mkdir(parents=True)
    (root / "templates").mkdir()
    (root / "templates" / "author.html.jinja").touch()
    (root / "templates" / "index.html.jinja").touch()
    (root / "authoring_static").mkdir()
    (root / "static").mkdir()
    (root / "content/media/manifest.json").write_text(
        '{"assets": []}', encoding="utf-8"
    )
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
    return root


class WorkspaceTests(unittest.TestCase):
    def test_running_from_application_checkout_prefers_remembered_site(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            site = make_project(root / "blog")
            state_file = root / "state.json"
            select_author_project(project_dir=site, state_file=state_file)

            selected = select_author_project(
                state_file=state_file,
                cwd=APPLICATION_ROOT,
                interactive=False,
            )

            self.assertEqual(selected, site)

    def test_initializes_empty_directory_as_separate_site_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "application"
            for name in ("templates", "static", "authoring_static"):
                (source / name).mkdir(parents=True)
            (source / "templates/author.html.jinja").touch()
            (source / "templates/index.html.jinja").touch()
            target = root / "blog"
            target.mkdir()

            selected = initialize_author_project(target, application_root=source)

            self.assertEqual(selected, target)
            self.assertTrue((target / "content/posts").is_dir())
            self.assertTrue((target / "content/media/vv").is_dir())
            self.assertTrue((target / "templates/index.html.jinja").is_file())
            self.assertEqual(
                json.loads((target / "content/media/manifest.json").read_text())[
                    "last_allocated_id"
                ],
                0,
            )
            self.assertFalse((target / ".git").exists())

    def test_initializer_refuses_non_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "application"
            for name in ("templates", "static", "authoring_static"):
                (source / name).mkdir(parents=True)
            target = root / "blog"
            target.mkdir()
            preserved = target / "keep.txt"
            preserved.write_text("untouched", encoding="utf-8")

            with self.assertRaisesRegex(SourceError, "non-empty directory"):
                initialize_author_project(target, application_root=source)
            self.assertEqual(preserved.read_text(encoding="utf-8"), "untouched")

    def test_selected_project_is_persisted_and_can_be_reopened(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = make_project(root / "first")
            second = make_project(root / "second")
            state_file = root / "config" / "author" / "state.json"

            selected = select_author_project(
                project_dir=first,
                state_file=state_file,
                cwd=root,
            )
            self.assertEqual(selected, first)

            select_author_project(
                project_dir=second,
                state_file=state_file,
                cwd=root,
            )
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(state["last_project"], str(second))
            self.assertEqual(state["recent_projects"], [str(second), str(first)])

            reopened_last = select_author_project(
                state_file=state_file,
                cwd=root,
                interactive=False,
            )
            self.assertEqual(reopened_last, second)

            reopened = select_author_project(
                setup=True,
                state_file=state_file,
                cwd=root,
                interactive=True,
                input_fn=lambda _prompt: "2",
            )
            self.assertEqual(reopened, first)

    def test_setup_requires_interactive_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(SourceError, "interactive terminal"):
                select_author_project(
                    setup=True,
                    state_file=Path(temporary) / "state.json",
                    interactive=False,
                )

    def test_missing_current_and_recent_projects_give_recovery_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(SourceError, "folio --setup"):
                select_author_project(
                    state_file=root / "state.json",
                    cwd=root,
                    interactive=False,
                )


if __name__ == "__main__":
    unittest.main()
