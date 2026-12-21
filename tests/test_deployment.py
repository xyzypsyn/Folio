import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.builder import build
from src.deployment import create_pages_project, deploy_pages, list_pages_projects
from src.frontmatter import SourceError


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DeploymentTests(unittest.TestCase):
    def make_project(self, root: Path) -> None:
        (root / "content/posts").mkdir(parents=True)
        (root / "content/media/vv").mkdir(parents=True)
        shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
        shutil.copytree(PROJECT_ROOT / "static", root / "static")
        (root / "content/media/manifest.json").write_text(
            json.dumps({"assets": [], "last_allocated_id": 0}),
            encoding="utf-8",
        )

        (root / "config.toml").write_text(
            """[site]
title = "Test journal"

[paths]
posts = "content/posts"
media = "content/media/vv"
media_manifest = "content/media/manifest.json"
templates = "templates"
static = "static"
output = "release/site"

[deploy]
provider = "cloudflare_pages"
project_name = "test-journal"
branch = "main"
""",
            encoding="utf-8",
        )

    def test_submit_header_link_follows_site_setting(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            build(root)
            output = root / "release/site/index.html"
            self.assertNotIn('href="./submit.html">Submit</a>', output.read_text(encoding="utf-8"))
            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    'title = "Test journal"', 'title = "Test journal"\nshow_submit_link = true'
                ),
                encoding="utf-8",
            )
            build(root)
            self.assertIn('href="./submit.html">Submit</a>', output.read_text(encoding="utf-8"))

    def test_builds_configured_output_and_calls_wrangler_with_explicit_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            completed = subprocess.CompletedProcess(
                args=["wrangler"],
                returncode=0,
                stdout="Deployment complete",
                stderr="",
            )
            with (
                patch("src.deployment.shutil.which", return_value="/usr/bin/wrangler"),
                patch("src.deployment.subprocess.run", return_value=completed) as run,
            ):
                output = deploy_pages(root)

            self.assertEqual(output, "Deployment complete")
            self.assertTrue((root / "release/site/index.html").is_file())
            command = run.call_args.args[0]
            self.assertEqual(
                command,
                [
                    "/usr/bin/wrangler",
                    "pages",
                    "deploy",
                    str((root / "release/site").resolve()),
                    "--project-name",
                    "test-journal",
                    "--branch",
                    "main",
                ],
            )
            self.assertEqual(run.call_args.kwargs["cwd"], root)

    def test_reports_wrangler_failures(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            failed = subprocess.CompletedProcess(
                args=["wrangler"],
                returncode=1,
                stdout="",
                stderr="Not authenticated",
            )
            with (
                patch("src.deployment.shutil.which", return_value="/usr/bin/wrangler"),
                patch("src.deployment.subprocess.run", return_value=failed),
            ):
                with self.assertRaisesRegex(SourceError, "Not authenticated"):
                    deploy_pages(root)

    def test_requires_wrangler_in_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            with patch("src.deployment._wrangler_executable", return_value=None):
                with self.assertRaisesRegex(SourceError, "Wrangler CLI was not found"):
                    deploy_pages(root)

    def test_lists_wrangler_pages_projects_for_settings_picker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            listed = subprocess.CompletedProcess(
                args=["wrangler"],
                returncode=0,
                stdout=json.dumps(
                    [
                        {
                            "Project Name": "zeta",
                            "Git Provider": "github",
                            "Production Branch": "main",
                        },
                        {"Project Name": "alpha", "Git Provider": "github"},
                        {"name": "legacy", "production_branch": "production"},
                    ]
                ),
                stderr="",
            )
            with (
                patch("src.deployment.shutil.which", return_value="/usr/bin/wrangler"),
                patch("src.deployment.subprocess.run", return_value=listed) as run,
            ):
                projects = list_pages_projects(root)

            self.assertEqual(
                projects,
                [
                    {"name": "alpha", "production_branch": ""},
                    {"name": "legacy", "production_branch": "production"},
                    {"name": "zeta", "production_branch": "main"},
                ],
            )
            self.assertEqual(
                run.call_args.args[0],
                ["/usr/bin/wrangler", "pages", "project", "list", "--json"],
            )

    def test_creates_pages_project_and_reads_assigned_domain(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            initial = subprocess.CompletedProcess([], 0, "[]", "")
            created = subprocess.CompletedProcess([], 0, "Created", "")
            listed = subprocess.CompletedProcess(
                [], 0,
                json.dumps([{"Project Name": "new-site", "Project Domains": "new-site.pages.dev"}]),
                "",
            )
            with (
                patch("src.deployment.shutil.which", return_value="/usr/bin/wrangler"),
                patch("src.deployment.subprocess.run", side_effect=[initial, created, listed]) as run,
            ):
                result = create_pages_project(root, "new-site", "main")
            self.assertEqual(result["domain"], "new-site.pages.dev")
            self.assertEqual(
                run.call_args_list[1].args[0],
                ["/usr/bin/wrangler", "pages", "project", "create", "new-site", "--production-branch", "main"],
            )

    def test_does_not_create_duplicate_pages_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            listed = subprocess.CompletedProcess([], 0, '[{"name":"new-site"}]', "")
            with (
                patch("src.deployment.shutil.which", return_value="/usr/bin/wrangler"),
                patch("src.deployment.subprocess.run", return_value=listed) as run,
            ):
                with self.assertRaisesRegex(SourceError, "already exists"):
                    create_pages_project(root, "new-site", "main")
            self.assertEqual(run.call_count, 1)

    def test_requires_cloudflare_pages_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").split("[deploy]")[0],
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SourceError, "add a \\[deploy\\] table"):
                deploy_pages(root)

    def test_build_rejects_output_that_overlaps_project_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    'output = "release/site"', 'output = "content"'
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SourceError, "must not overlap paths.posts"):
                build(root)
            self.assertTrue((root / "content/posts").is_dir())

            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    'output = "content"', 'output = ".author-preview"'
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                SourceError,
                "must not overlap the local Folio preview",
            ):
                build(root)


if __name__ == "__main__":
    unittest.main()
