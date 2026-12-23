import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen
from unittest.mock import patch

from PIL import Image

from src.authoring import create_post, get_post_history, get_post_record, update_post
from src.builder import build
from src.image_import import SUPPORTED_UPLOAD_EXTENSIONS
from src.webapp import create_app
from src.workspaces import initialize_author_project


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class WebAuthoringTests(unittest.TestCase):
    def test_editor_only_advertises_installed_image_capabilities(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            app = create_app(root)
            app.testing = True
            page = app.test_client().get("/")

            self.assertEqual(page.status_code, 200)
            self.assertIn(
                (
                    b'data-dng-supported="true"'
                    if ".dng" in SUPPORTED_UPLOAD_EXTENSIONS
                    else b'data-dng-supported="false"'
                ),
                page.data,
            )

    def test_cached_older_post_build_reports_output_fresh(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(Path(temporary) / "cache")},
            ):
                for index in range(11):
                    create_post(
                        root,
                        slug=f"entry-{index:02d}",
                        title=f"Entry {index:02d}",
                        status="published",
                        timestamp=f"2026-12-20T00:00:{index:02d}Z",
                        items=[{"type": "text", "text": f"Body {index:02d}."}],
                    )

                app = create_app(root)
                app.testing = True
                client = app.test_client()
                page = client.get("/preview-build?desktop=1")
                self.assertIn(b"has not been built yet", page.data)
                with client.session_transaction() as session:
                    csrf_token = session["csrf_token"]

                first_build = client.post("/api/build", data={"csrf_token": csrf_token})
                self.assertEqual(first_build.status_code, 200)
                self.assertFalse(first_build.json["output_stale"])
                index_path = root / "build/index.html"
                index_mtime = index_path.stat().st_mtime_ns

                update_post(
                    root,
                    slug="entry-00",
                    title="Updated oldest entry",
                    timestamp="2026-12-20T00:00:00Z",
                    status="published",
                    summary="",
                    items=[{"type": "text", "text": "Updated old content."}],
                )
                stale_page = client.get("/preview-build?desktop=1")
                self.assertIn(b"needs a build", stale_page.data)

                updated_build = client.post(
                    "/api/build",
                    data={"csrf_token": csrf_token},
                )
                self.assertEqual(updated_build.status_code, 200)
                self.assertFalse(updated_build.json["output_stale"])
                self.assertEqual(index_path.stat().st_mtime_ns, index_mtime)
                self.assertIn(
                    "Updated oldest entry",
                    (root / "build/older-001.html").read_text(encoding="utf-8"),
                )
                app.extensions["author_built_site_preview"].stop()

    def test_save_post_accepts_markdown_text_items_and_builds_them(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            for directory in ("templates", "static", "authoring_static"):
                shutil.copytree(PROJECT_ROOT / directory, root / directory)
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}', encoding="utf-8"
            )
            (root / "config.toml").write_text(
                '[site]\ntitle = "Markdown save test"\nlanguage = "en"\n'
                '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n'
                'templates = "templates"\nstatic = "static"\noutput = "build"\n',
                encoding="utf-8",
            )

            app = create_app(root)
            app.testing = True
            client = app.test_client()
            page = client.get("/")
            self.assertEqual(page.status_code, 200)
            with client.session_transaction() as session:
                csrf_token = session["csrf_token"]

            response = client.post(
                "/api/posts",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(
                        {
                            "title": "Markdown entry",
                            "slug": "markdown-entry",
                            "status": "draft",
                            "summary": "",
                            "items": [
                                {
                                    "type": "text",
                                    "title": "",
                                    "text": "A **Markdown** paragraph.",
                                }
                            ],
                        }
                    ),
                },
                content_type="multipart/form-data",
            )

            self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
            source = root / response.json["post"]
            self.assertIn("text: A **Markdown** paragraph.", source.read_text(encoding="utf-8"))
            self.assertNotIn("html:", source.read_text(encoding="utf-8"))
            self.assertEqual(build(root, include_drafts=True), (0, 1))
            generated = (root / ".author-preview/index.html").read_text(encoding="utf-8")
            self.assertIn("<strong>Markdown</strong>", generated)

    def test_settings_can_confirm_empty_site_action_with_data_retention(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}', encoding="utf-8"
            )
            (root / "config.toml").write_text(
                '[site]\ntitle = "Test site"\nlanguage = "en"\n'
                '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n'
                'templates = "templates"\nstatic = "static"\noutput = "build"\n',
                encoding="utf-8",
            )
            app = create_app(root)
            app.testing = True
            client = app.test_client()
            page = client.get("/settings?desktop=1")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"Keep posts, media, and revision history", page.data)
            self.assertIn(b"Optional message on the empty index", page.data)
            settings_script = client.get("/authoring-static/settings.js")
            self.assertEqual(settings_script.status_code, 200)
            settings_script_text = settings_script.get_data(as_text=True)
            settings_script.close()
            self.assertIn(
                "uploads all posts still marked Published",
                settings_script_text,
            )
            self.assertIn(
                "This temporary empty index and message are not deployed",
                settings_script_text,
            )
            with client.session_transaction() as session:
                csrf = session["csrf_token"]

            unconfirmed = client.post(
                "/api/site/empty",
                data={"csrf_token": csrf, "keep_data": "yes"},
            )
            self.assertEqual(unconfirmed.status_code, 400)

            with patch(
                "src.webapp.clear_site",
                return_value={
                    "published": 0,
                    "drafts": 0,
                    "output": str(root / "build"),
                    "kept_data": True,
                },
            ) as clear:
                response = client.post(
                    "/api/site/empty",
                    data={
                        "csrf_token": csrf,
                        "confirm": "yes",
                        "keep_data": "yes",
                        "message": "Back soon",
                    },
                )

            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json["cleared"])
            clear.assert_called_once_with(
                root.resolve(),
                keep_data=True,
                message="Back soon",
            )

    def test_desktop_stream_pages_posts_and_saves_independent_edits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            for directory in ("templates", "static", "authoring_static"):
                shutil.copytree(PROJECT_ROOT / directory, root / directory)
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}', encoding="utf-8"
            )
            (root / "config.toml").write_text(
                '[site]\ntitle = "Stream test"\nlanguage = "en"\n'
                '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n'
                'templates = "templates"\nstatic = "static"\noutput = "build"\n',
                encoding="utf-8",
            )
            for index in range(18):
                slug = f"stream-{index:02d}"
                status = "draft" if index == 16 else "published"
                timestamp = f"2026-12-{index + 1:02d}T12:00:00Z"
                (root / "content/posts" / f"2026-12-{index + 1:02d}-{slug}.txt").write_text(
                    "---\n"
                    f"date: 2026-12-{index + 1:02d}\n"
                    f"timestamp: '{timestamp}'\n"
                    f"slug: {slug}\n"
                    f"status: {status}\n"
                    f"title: Stream post {index:02d}\n"
                    "summary: ''\n"
                    "items:\n"
                    "- type: text\n"
                    f"  text: Original {index:02d}\n"
                    "---\n",
                    encoding="utf-8",
                )

            app = create_app(root)
            app.testing = True
            client = app.test_client()
            page = client.get("/posts?desktop=1")
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.data.count(b'class="stream-post"'), 8)
            self.assertIn(b"Stream post 17", page.data)
            self.assertIn(b"Stream post 10", page.data)
            self.assertNotIn(b'src="/desktop/editor/stream-09', page.data)

            second = client.get("/api/desktop/posts?offset=8&limit=8").json
            third = client.get("/api/desktop/posts?offset=16&limit=8").json
            self.assertEqual(len(second["posts"]), 8)
            self.assertEqual(len(third["posts"]), 2)
            self.assertIsNone(third["next_offset"])
            self.assertEqual(second["posts"][0]["slug"], "stream-09")
            selected = client.get("/api/desktop/posts/stream-02")
            self.assertEqual(selected.status_code, 200)
            self.assertEqual(selected.json["post"]["title"], "Stream post 02")

            with client.session_transaction() as session:
                csrf = session["csrf_token"]
            for slug, title, status in (
                ("stream-17", "Newest edited independently", "published"),
                ("stream-16", "Draft edited independently", "draft"),
            ):
                record = get_post_record(root, slug)
                payload = {
                    "title": title,
                    "slug": slug,
                    "timestamp": record["timestamp"],
                    "status": status,
                    "summary": "",
                    "revision": record["_revision"],
                    "items": [{"type": "text", "html": f"<p>Body for {title}</p>"}],
                }
                response = client.put(
                    f"/api/posts/{slug}",
                    data={"csrf_token": csrf, "payload": json.dumps(payload)},
                    content_type="multipart/form-data",
                )
                self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
                self.assertEqual(response.json["slug"], slug)
                self.assertTrue(response.json["preview_stale"])

            self.assertEqual(get_post_record(root, "stream-17")["title"], "Newest edited independently")
            self.assertEqual(get_post_record(root, "stream-16")["title"], "Draft edited independently")
            self.assertFalse((root / ".author-preview/index.html").exists())
            with client.session_transaction() as session:
                csrf = session["csrf_token"]
            refreshed = client.post(
                "/api/built-site-preview",
                data={
                    "csrf_token": csrf,
                    "include_drafts": "yes",
                    "inline_preview": "yes",
                },
            )
            self.assertEqual(refreshed.status_code, 200, refreshed.get_data(as_text=True))
            client.post("/api/build", data={"csrf_token": csrf})
            published = (root / "build/index.html").read_text(encoding="utf-8")
            draft_preview = (root / ".author-preview/index.html").read_text(encoding="utf-8")
            self.assertIn("Newest edited independently", published)
            self.assertNotIn("Draft edited independently", published)
            self.assertIn("Draft edited independently", draft_preview)
            reopened = client.get("/desktop/editor/stream-17?desktop=1&stream=1")
            self.assertIn(b"Newest edited independently", reopened.data)

    def test_accessible_author_page_can_create_and_preview_a_post(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
            shutil.copytree(PROJECT_ROOT / "static", root / "static")
            shutil.copytree(PROJECT_ROOT / "authoring_static", root / "authoring_static")
            (root / "templates/author.html.jinja").write_text(
                "Stale site-local Author UI",
                encoding="utf-8",
            )
            (root / "authoring_static/posts.js").write_text(
                "Stale site-local Author script",
                encoding="utf-8",
            )
            (root / "config.toml").write_text(
                """[site]
title = "Test journal"
language = "en"

[paths]
posts = "content/posts"
media = "content/media/vv"
media_manifest = "content/media/manifest.json"
templates = "templates"
static = "static"
output = "build"

[deploy]
provider = "cloudflare_pages"
project_name = "test-journal"
branch = "main"
""",
                encoding="utf-8",
            )
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}',
                encoding="utf-8",
            )

            app = create_app(root)
            app.testing = True
            client = app.test_client()
            page = client.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"<h1>Folio</h1>", page.data)
            self.assertIn(b"Date and time", page.data)
            self.assertIn(b"Add image gallery", page.data)
            self.assertIn(b"Add YouTube video", page.data)
            self.assertIn(b"Build published site", page.data)
            self.assertIn(b"Build and open published site", page.data)
            self.assertIn(b"Build and open draft preview", page.data)
            self.assertNotIn(b"Stale site-local Author UI", page.data)
            self.assertIn(b"Post options", page.data)
            self.assertIn(b"Output directory &amp; Wrangler", page.data)
            self.assertIn(b"build/index.html", page.data)
            self.assertIn(b"Published index.html", page.data)
            self.assertIn(b"Blog dark mode", page.data)
            self.assertIn(b'id="blog-dark-mode"', page.data)
            self.assertIn(b'<option value="published" selected>', page.data)
            self.assertIn(b'id="deploy-dialog"', page.data)
            self.assertIn(b'target="_blank"', page.data)
            self.assertIn(b"Deploy to Cloudflare Pages", page.data)
            self.assertIn(b'id="save-progress-bar"', page.data)
            self.assertIn(b'id="save-progress-label"', page.data)
            self.assertNotIn(b"Project workspace", page.data)
            self.assertIn(b'aria-live="polite"', page.data)
            self.assertIn(
                "frame-src 'self' https://www.youtube-nocookie.com",
                page.headers["Content-Security-Policy"],
            )
            self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(client.get("/", base_url="http://untrusted.example").status_code, 400)
            empty_posts_page = client.get("/posts")
            self.assertEqual(empty_posts_page.status_code, 200)
            self.assertIn(b"No posts match these filters.", empty_posts_page.data)
            desktop_redirect = client.get("/?desktop=1")
            self.assertEqual(desktop_redirect.status_code, 302)
            desktop_page = client.get("/posts?desktop=1")
            self.assertEqual(desktop_page.status_code, 200)
            self.assertIn(b'class="desktop-workspace desktop-post-stream-page"', desktop_page.data)
            self.assertIn(b"Project workspace", desktop_page.data)
            self.assertIn(b"Preview &amp; Build", desktop_page.data)
            self.assertIn(b"No posts yet", desktop_page.data)
            self.assertIn(b"Older posts load as you scroll", desktop_page.data)
            self.assertIn(b'id="desktop-sidebar-toggle"', desktop_page.data)
            self.assertIn(b'aria-controls="desktop-sidebar"', desktop_page.data)
            self.assertIn(b'id="desktop-new-post"', desktop_page.data)
            self.assertNotIn(b'id="dedicated-preview-frame"', desktop_page.data)
            preview_build_page = client.get("/preview-build?desktop=1")
            self.assertEqual(preview_build_page.status_code, 200)
            self.assertIn(b'id="dedicated-preview-frame"', preview_build_page.data)
            self.assertIn(b"Preview, Build &amp; Deploy", preview_build_page.data)
            self.assertIn(b'id="dedicated-deploy-button"', preview_build_page.data)
            self.assertIn(b"Draft preview", preview_build_page.data)
            self.assertIn(b"Published output", preview_build_page.data)
            self.assertIn(b"Confirm &amp; deploy", preview_build_page.data)
            self.assertIn(b'id="dedicated-deploy-progress"', preview_build_page.data)
            self.assertIn(b'role="log"', preview_build_page.data)
            dialog_position = preview_build_page.data.index(b'<dialog id="dedicated-deploy-dialog"')
            actions_position = preview_build_page.data.index(b'id="dedicated-deploy-confirm"')
            progress_position = preview_build_page.data.index(b'id="dedicated-deploy-progress"')
            self.assertGreater(progress_position, dialog_position)
            self.assertGreater(progress_position, actions_position)
            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").split("\n[deploy]", 1)[0] + "\n",
                encoding="utf-8",
            )
            preview_without_deploy = client.get("/preview-build?desktop=1")
            self.assertIn(b"Preview &amp; Build", preview_without_deploy.data)
            self.assertNotIn(b'id="dedicated-deploy-button"', preview_without_deploy.data)
            new_editor = client.get("/desktop/editor/new?desktop=1&stream=1")
            self.assertEqual(new_editor.status_code, 200)
            self.assertIn(b'class="desktop-workspace stream-editor"', new_editor.data)
            self.assertIn(b"Hide options", new_editor.data)
            self.assertIn(b'data-stream-item="true"', new_editor.data)
            desktop_post_api = client.get("/api/desktop/posts?offset=0")
            self.assertEqual(desktop_post_api.status_code, 200)
            self.assertEqual(desktop_post_api.json["posts"], [])
            self.assertEqual(client.get("/api/desktop/posts?offset=-1").status_code, 400)
            desktop_posts = client.get("/posts?desktop=1")
            self.assertIn(b"desktop-post-list", desktop_posts.data)
            media_page = client.get("/media")
            self.assertEqual(media_page.status_code, 200)
            self.assertIn(b"Media files, manifest ownership", media_page.data)
            settings_page = client.get("/settings")
            self.assertEqual(settings_page.status_code, 200)
            self.assertIn(b"Output directory", settings_page.data)
            self.assertIn(b"Dark mode for the blog", settings_page.data)
            self.assertIn(b"Load Pages projects from Wrangler", settings_page.data)
            self.assertIn(b"Create Pages project", settings_page.data)
            self.assertIn(b"Use a monospace font for the blog", settings_page.data)
            self.assertIn(b"Publish RSS feed (z.xml)", settings_page.data)
            css_response = client.get("/authoring-static/author.css")
            self.assertEqual(css_response.status_code, 200)
            css_response.close()
            js_response = client.get("/authoring-static/author.js")
            self.assertEqual(js_response.status_code, 200)
            self.assertIn(b"from this upload", js_response.data)
            self.assertIn(b"one or more MP3 audio files", js_response.data)
            self.assertIn(b"audio-file-label", js_response.data)
            self.assertIn(b"/api/build", js_response.data)
            js_response.close()
            settings_script = client.get("/authoring-static/settings.js")
            self.assertEqual(settings_script.status_code, 200)
            self.assertIn(b"/api/settings/pages-projects", settings_script.data)
            settings_script.close()

            with client.session_transaction() as session:
                csrf_token = session["csrf_token"]

            with patch(
                "src.webapp.list_pages_projects",
                return_value=[
                    {"name": "test-journal", "production_branch": "main"}
                ],
            ):
                projects_response = client.post(
                    "/api/settings/pages-projects",
                    data={"csrf_token": csrf_token},
                )
            self.assertEqual(projects_response.status_code, 200)
            self.assertEqual(
                projects_response.json["projects"],
                [{"name": "test-journal", "production_branch": "main"}],
            )

            self.assertEqual(client.post("/api/settings/pages-projects/create").status_code, 403)
            project = {"name": "new-site", "production_branch": "main", "domain": "new-site.pages.dev"}
            with patch("src.webapp.create_and_configure_pages_project", return_value=project) as create:
                response = client.post(
                    "/api/settings/pages-projects/create",
                    data={"csrf_token": csrf_token, "confirm": "yes", "project_name": "new-site", "branch": "main"},
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["project"], project)
            create.assert_called_once_with(root.resolve(), "new-site", "main")

            unauthorized_deploy = client.post("/api/deploy")
            self.assertEqual(unauthorized_deploy.status_code, 403)
            with patch("src.webapp.deploy_pages", return_value="Deployment complete") as deploy:
                deploy_response = client.post(
                    "/api/deploy",
                    data={"csrf_token": csrf_token},
                    content_type="multipart/form-data",
                )
            self.assertEqual(deploy_response.status_code, 200)
            self.assertEqual(
                deploy_response.json,
                {"deployed": True, "output": "Deployment complete"},
            )
            deploy.assert_called_once_with(root.resolve())

            rejected = client.post(
                "/api/posts",
                data={"payload": "{}"},
                content_type="multipart/form-data",
            )
            self.assertEqual(rejected.status_code, 403)

            image_buffer = io.BytesIO()
            Image.new("RGB", (3, 3), "purple").save(image_buffer, format="PNG")
            image_buffer.seek(0)
            payload = {
                "title": "",
                "slug": "web-entry",
                "timestamp": "2026-12-16T17:05:14Z",
                "status": "published",
                "summary": "",
                "items": [
                    {
                        "type": "gallery",
                        "title": "",
                        "media": [{"file_key": "asset-0", "alt": "Purple square"}],
                    },
                    {
                        "type": "youtube",
                        "title": "Unlisted test clip",
                        "video_url": "https://youtu.be/abcdefghijk",
                    },
                    {
                        "type": "document",
                        "title": "Attached PDF",
                        "file_key": "asset-1",
                    },
                ],
            }
            pdf_buffer = io.BytesIO(b"%PDF-1.4\n% Folio test PDF\n%%EOF\n")
            response = client.post(
                "/api/posts",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(payload),
                    "asset-0": (image_buffer, "purple.png"),
                    "asset-1": (pdf_buffer, "attachment.pdf"),
                },
                content_type="multipart/form-data",
            )

            self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
            self.assertTrue(response.json["preview_stale"])
            self.assertFalse((root / ".author-preview/index.html").exists())
            preview_response = client.get("/preview/")
            self.assertEqual(preview_response.status_code, 200)
            self.assertIn(
                "https://www.youtube-nocookie.com",
                preview_response.headers["Content-Security-Policy"],
            )
            preview_response.close()
            published_preview_response = client.get("/published-preview/")
            self.assertEqual(published_preview_response.status_code, 404)
            built = client.post("/api/build", data={"csrf_token": csrf_token})
            self.assertEqual(built.status_code, 200, built.get_data(as_text=True))
            published_preview_response = client.get("/published-preview/")
            self.assertEqual(published_preview_response.status_code, 200)
            self.assertIn(b"Purple square", published_preview_response.data)
            published_preview_response.close()
            posts_page = client.get("/posts")
            self.assertEqual(posts_page.status_code, 200)
            self.assertIn(b">Open PDF</a>", posts_page.data)
            posts_page.close()
            generated = (root / "build/index.html").read_text(encoding="utf-8")
            self.assertIn("12-16-26 17:05:14 UTC", generated)
            self.assertIn('alt="Purple square"', generated)
            self.assertIn(
                'src="https://www.youtube-nocookie.com/embed/abcdefghijk?enablejsapi=1"',
                generated,
            )
            self.assertIn('title="Unlisted test clip"', generated)
            self.assertIn(
                'href="./vv/00002.pdf" target="_blank" rel="noopener">Open PDF</a>',
                generated,
            )
            self.assertTrue((root / "content/media/vv/00001.png").is_file())
            author_pdf = client.get("/author-media/00002.pdf")
            self.assertEqual(author_pdf.status_code, 200)
            self.assertEqual(author_pdf.data, b"%PDF-1.4\n% Folio test PDF\n%%EOF\n")
            author_pdf.close()

            mismatched_image = io.BytesIO()
            Image.new("RGB", (3, 3), "orange").save(mismatched_image, format="PNG")
            mismatched_image.seek(0)
            mismatch_payload = {
                "title": "",
                "slug": "bad-image-entry",
                "timestamp": "2026-12-16T17:05:14Z",
                "status": "draft",
                "summary": "",
                "items": [
                    {
                        "type": "gallery",
                        "title": "",
                        "media": [{"file_key": "asset-0", "alt": ""}],
                    }
                ],
            }
            mismatch_response = client.post(
                "/api/posts",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(mismatch_payload),
                    "asset-0": (mismatched_image, "misnamed.jpg"),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(mismatch_response.status_code, 400)
            self.assertIn(
                "misnamed.jpg: file contents are PNG, but the .jpg extension requires JPEG",
                mismatch_response.json["error"],
            )
            self.assertNotIn("/tmp/", mismatch_response.json["error"])

            edit_page = client.get("/edit/web-entry")
            self.assertEqual(edit_page.status_code, 200)
            self.assertIn(b"Edit post", edit_page.data)
            self.assertIn(b"00001.png", edit_page.data)
            self.assertIn(b'data-initial-post="', edit_page.data)
            posts_page = client.get("/posts")
            self.assertIn(b'href="/edit/web-entry"', posts_page.data)

            edited_payload = {
                "title": "Edited browser entry",
                "slug": "web-entry",
                "timestamp": "2026-12-16T17:05:14Z",
                "status": "published",
                "summary": "Updated in the browser.",
                "revision": get_post_record(root, "web-entry")["_revision"],
                "items": [
                    {
                        "type": "gallery",
                        "title": "",
                        "media": [{"file": "00001.png", "alt": "Updated alt"}],
                    },
                    {
                        "type": "youtube",
                        "title": "Unlisted test clip",
                        "video_url": "https://youtu.be/abcdefghijk",
                    },
                ],
            }
            edit_response = client.put(
                "/api/posts/web-entry",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(edited_payload),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(
                edit_response.status_code,
                200,
                edit_response.get_data(as_text=True),
            )
            updated_source = next((root / "content/posts").glob("*-web-entry.txt"))
            self.assertIn("title: Edited browser entry", updated_source.read_text())
            self.assertTrue(edit_response.json["preview_stale"])
            client.post("/api/build", data={"csrf_token": csrf_token})
            self.assertIn('alt="Updated alt"', (root / "build/index.html").read_text())

            history_page = client.get("/history/web-entry")
            self.assertEqual(history_page.status_code, 200)
            self.assertIn(b"Restore this revision", history_page.data)
            original_revision = get_post_history(root, "web-entry")[0]["revision"]
            comparison_page = client.get(
                f"/history/web-entry?compare={original_revision}"
            )
            self.assertEqual(comparison_page.status_code, 200)
            self.assertIn(b"Changes from this revision to the current post", comparison_page.data)
            self.assertIn(b"Edited browser entry", comparison_page.data)
            self.assertIn(b"does not automatically prune old revisions", comparison_page.data)
            stale_payload = {**edited_payload, "title": "Stale edit"}
            stale_response = client.put(
                "/api/posts/web-entry",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(stale_payload),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(stale_response.status_code, 409)

            restored_response = client.post(
                f"/history/web-entry/{original_revision}",
                data={"csrf_token": csrf_token, "confirm": "yes"},
            )
            self.assertEqual(restored_response.status_code, 302)
            restored_source = next((root / "content/posts").glob("*-web-entry.txt"))
            self.assertNotIn("Edited browser entry", restored_source.read_text())
            client.post("/api/build", data={"csrf_token": csrf_token})
            self.assertIn('alt="Purple square"', (root / "build/index.html").read_text())
            self.assertEqual(len(get_post_history(root, "web-entry")), 2)
            media_page = client.get("/media")
            self.assertEqual(media_page.status_code, 200)
            self.assertIn(b"Media files, manifest ownership", media_page.data)

            draft_payload = {
                "title": "Working draft",
                "slug": "working-draft",
                "timestamp": "2026-12-17T17:05:14Z",
                "status": "draft",
                "summary": "",
                "items": [{"type": "text", "title": "", "html": "<p>Not public yet.</p>"}],
            }
            draft_response = client.post(
                "/api/posts",
                data={
                    "csrf_token": csrf_token,
                    "payload": json.dumps(draft_payload),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(
                draft_response.status_code,
                201,
                draft_response.get_data(as_text=True),
            )
            self.assertTrue(draft_response.json["preview_stale"])
            public_site = (root / "build/index.html").read_text(encoding="utf-8")
            refreshed_preview = client.post(
                "/api/built-site-preview",
                data={
                    "csrf_token": csrf_token,
                    "include_drafts": "yes",
                    "inline_preview": "yes",
                },
            )
            self.assertEqual(
                refreshed_preview.status_code,
                200,
                refreshed_preview.get_data(as_text=True),
            )
            private_preview = (root / ".author-preview/index.html").read_text(
                encoding="utf-8"
            )
            self.assertNotIn("working-draft", public_site)
            self.assertIn("working-draft", private_preview)
            self.assertIn("Draft preview only", private_preview)
            published_preview_after_draft = client.get("/published-preview/")
            self.assertEqual(published_preview_after_draft.status_code, 200)
            self.assertNotIn(b"working-draft", published_preview_after_draft.data)
            published_preview_after_draft.close()

            posts_page = client.get("/posts?q=working&status=draft")
            self.assertEqual(posts_page.status_code, 200)
            self.assertIn(b"Working draft", posts_page.data)
            self.assertIn(b"Not public yet.", posts_page.data)
            self.assertNotIn(b"Unlisted test clip", posts_page.data)

            settings_response = client.put(
                "/api/settings",
                data={
                    "csrf_token": csrf_token,
                    "output": "release",
                    "site_title": "Test Journal Online",
                    "email": "contact@example.test",
                    "phone": "+1 555 010 9876",
                    "social_links_submitted": "1",
                    "social_instagram": "@test_journal",
                    "monospace_font_submitted": "1",
                    "monospace_font": "on",
                    "rss_enabled_submitted": "1",
                    "rss_enabled": "on",
                    "suggest_filename_labels_submitted": "1",
                    "use_image_filename_as_alt_submitted": "1",
                    "use_image_filename_as_alt": "on",
                    "pages_enabled": "on",
                    "project_name": "test-journal",
                    "branch": "main",
                },
            )
            self.assertEqual(settings_response.status_code, 200)
            self.assertEqual(settings_response.json["settings"]["output"], "release")
            self.assertTrue(settings_response.json["settings"]["monospace_font"])
            self.assertTrue(settings_response.json["settings"]["rss_enabled"])
            self.assertFalse(settings_response.json["settings"]["suggest_filename_labels"])
            self.assertTrue(settings_response.json["settings"]["use_image_filename_as_alt"])
            self.assertEqual(settings_response.json["settings"]["social_links"]["instagram"], "@test_journal")
            self.assertEqual(
                settings_response.json["settings"]["site_title"],
                "Test Journal Online",
            )
            self.assertEqual(
                settings_response.json["settings"]["email"],
                "contact@example.test",
            )
            self.assertEqual(
                settings_response.json["settings"]["phone"],
                "+1 555 010 9876",
            )
            refreshed_author_page = client.get("/")
            self.assertIn(b"Test Journal Online", refreshed_author_page.data)
            self.assertNotIn(b"Editing <strong>Test journal</strong>", refreshed_author_page.data)
            self.assertIn(b"test-journal", refreshed_author_page.data)
            self.assertIn(b"release/index.html", refreshed_author_page.data)
            self.assertIn(b"Deploy to Cloudflare Pages", refreshed_author_page.data)
            self.assertIn(b"Build published site", refreshed_author_page.data)

            unauthorized_build = client.post("/build")
            self.assertEqual(unauthorized_build.status_code, 403)
            cross_origin_build_api = client.post(
                "/api/build",
                headers={"Origin": "http://attacker.example"},
            )
            self.assertEqual(cross_origin_build_api.status_code, 403)
            build_api_response = client.post(
                "/api/build",
                headers={"Origin": "http://localhost"},
                base_url="http://localhost",
            )
            self.assertEqual(build_api_response.status_code, 200)
            self.assertEqual(build_api_response.json["published"], 1)
            self.assertEqual(build_api_response.json["drafts"], 1)
            self.assertEqual(
                build_api_response.json["output"],
                str(root / "release"),
            )
            cross_origin_build = client.post(
                "/build",
                data={"csrf_token": csrf_token, "return_to": "/posts"},
                headers={"Origin": "http://attacker.example"},
            )
            self.assertEqual(cross_origin_build.status_code, 403)
            build_response = client.post(
                "/build",
                data={"return_to": "/posts"},
                headers={"Origin": "http://localhost"},
                base_url="http://localhost",
            )
            self.assertEqual(build_response.status_code, 302)
            self.assertEqual(build_response.headers["Location"], "/posts")
            posts_page = client.get("/posts")
            self.assertIn(b' class="post-card-actions"', posts_page.data)
            self.assertIn(b"View post", posts_page.data)
            self.assertIn(b'class="post-view-toggle"', posts_page.data)
            self.assertIn(b'aria-expanded="false"', posts_page.data)
            self.assertIn(b'class="inline-post-preview"', posts_page.data)
            self.assertIn(b' class="post-status-form"', posts_page.data)
            self.assertIn(b' class="delete-post-form"', posts_page.data)
            self.assertIn(b'data-api-action="/api/posts/', posts_page.data)
            self.assertIn(b"Publish", posts_page.data)
            self.assertIn(b"Revert to draft", posts_page.data)
            self.assertIn(b"Built 1 published post(s)", posts_page.data)
            posts_script = client.get("/authoring-static/posts.js")
            self.assertEqual(posts_script.status_code, 200)
            self.assertIn(b"window.confirm", posts_script.data)
            self.assertIn(b"/api/build", posts_script.data)
            self.assertIn(b"dataset.apiAction", posts_script.data)
            self.assertNotIn(b"Stale site-local Author script", posts_script.data)
            posts_script.close()

            cross_origin_status = client.post(
                "/api/posts/working-draft/status",
                data={"csrf_token": csrf_token, "status": "published"},
                headers={"Origin": "http://attacker.example"},
            )
            self.assertEqual(cross_origin_status.status_code, 403)
            invalid_status = client.post(
                "/api/posts/working-draft/status",
                data={"csrf_token": csrf_token, "status": "archived"},
            )
            self.assertEqual(invalid_status.status_code, 400)
            publish_draft_response = client.post(
                "/api/posts/working-draft/status",
                data={"csrf_token": csrf_token, "status": "published"},
            )
            self.assertEqual(publish_draft_response.status_code, 200)
            self.assertEqual(publish_draft_response.json["status"], "published")
            self.assertEqual(publish_draft_response.json["published"], 2)
            self.assertEqual(publish_draft_response.json["drafts"], 0)
            self.assertTrue(publish_draft_response.json["output_stale"])
            client.post("/api/build", data={"csrf_token": csrf_token})
            self.assertIn(
                "working-draft",
                (root / "release/index.html").read_text(encoding="utf-8"),
            )
            revert_draft_response = client.post(
                "/api/posts/working-draft/status",
                data={"csrf_token": csrf_token, "status": "draft"},
            )
            self.assertEqual(revert_draft_response.status_code, 200)
            self.assertEqual(revert_draft_response.json["status"], "draft")
            self.assertEqual(revert_draft_response.json["published"], 1)
            self.assertEqual(revert_draft_response.json["drafts"], 1)
            client.post("/api/build", data={"csrf_token": csrf_token})
            self.assertNotIn(
                "working-draft",
                (root / "release/index.html").read_text(encoding="utf-8"),
            )

            unauthorized_preview = client.post("/api/built-site-preview")
            self.assertEqual(unauthorized_preview.status_code, 403)
            inline_preview_response = client.post(
                "/api/built-site-preview",
                data={"csrf_token": csrf_token, "inline_preview": "yes"},
            )
            self.assertEqual(
                inline_preview_response.status_code,
                200,
                inline_preview_response.get_data(as_text=True),
            )
            self.assertTrue(inline_preview_response.json["inline_preview"])
            self.assertEqual(
                inline_preview_response.json["url"],
                "/published-preview/",
            )
            self.assertIsNone(app.extensions["author_built_site_preview"]._server)
            with client.get(inline_preview_response.json["url"]) as response:
                inline_site = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn("Purple square", inline_site)
                self.assertNotIn("working-draft", inline_site)

            built_site_response = client.post(
                "/api/built-site-preview",
                data={"csrf_token": csrf_token},
            )
            self.assertEqual(
                built_site_response.status_code,
                200,
                built_site_response.get_data(as_text=True),
            )
            self.assertEqual(
                built_site_response.json["output"],
                str(root / "release"),
            )
            self.assertFalse(built_site_response.json["drafts_included"])
            self.assertTrue(built_site_response.json["url"].endswith("/index.html"))
            self.addCleanup(app.extensions["author_built_site_preview"].stop)
            with urlopen(built_site_response.json["url"], timeout=5) as response:
                built_site = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("Purple square", built_site)
                self.assertNotIn("working-draft", built_site)
                self.assertEqual(
                    response.headers["X-Content-Type-Options"],
                    "nosniff",
                )
            draft_preview_response = client.post(
                "/api/built-site-preview",
                data={"include_drafts": "yes"},
                headers={"Origin": "http://localhost"},
            )
            self.assertEqual(draft_preview_response.status_code, 200)
            self.assertTrue(draft_preview_response.json["drafts_included"])
            self.assertEqual(
                draft_preview_response.json["output"],
                str(root / ".author-preview"),
            )
            with urlopen(draft_preview_response.json["url"], timeout=5) as response:
                draft_preview = response.read().decode("utf-8")
                self.assertIn("working-draft", draft_preview)

            cross_origin_delete = client.post(
                "/api/posts/working-draft/delete",
                data={"csrf_token": csrf_token, "confirm": "yes"},
                headers={"Origin": "http://attacker.example"},
            )
            self.assertEqual(cross_origin_delete.status_code, 403)
            unconfirmed_delete = client.post(
                "/posts/working-draft/delete",
                data={"csrf_token": csrf_token},
            )
            self.assertEqual(unconfirmed_delete.status_code, 400)
            delete_response = client.post(
                "/api/posts/working-draft/delete",
                data={"csrf_token": csrf_token, "confirm": "yes"},
                headers={"Origin": "http://localhost"},
                base_url="http://localhost",
            )
            self.assertEqual(delete_response.status_code, 200)
            self.assertTrue(delete_response.json["deleted"])
            self.assertFalse((root / "content/posts/2026-12-17-working-draft.txt").exists())
            rebuilt_posts = client.get("/posts")
            self.assertIn(b"Deleted &#39;working-draft&#39;", rebuilt_posts.data)
            self.assertNotIn(b'data-post-title="Working draft"', rebuilt_posts.data)
            release_site = (root / "release/index.html").read_text(encoding="utf-8")
            self.assertNotIn("working-draft", release_site)
            self.assertIn('data-theme="light"', release_site)

            cross_origin_theme = client.put(
                "/api/settings/theme",
                data={"csrf_token": csrf_token, "dark_mode": "on"},
                headers={"Origin": "http://attacker.example"},
            )
            self.assertEqual(cross_origin_theme.status_code, 403)

            dark_theme_response = client.put(
                "/api/settings/theme",
                data={"csrf_token": csrf_token, "dark_mode": "on"},
                headers={"Origin": "http://localhost"},
                base_url="http://localhost",
            )
            self.assertEqual(dark_theme_response.status_code, 200)
            self.assertTrue(dark_theme_response.json["dark_mode"])
            self.assertTrue(dark_theme_response.json["output_stale"])
            release_dark = (root / "release/index.html").read_text(encoding="utf-8")
            self.assertIn('data-theme="light"', release_dark)
            client.post("/api/build", data={"csrf_token": csrf_token})
            release_dark = (root / "release/index.html").read_text(encoding="utf-8")
            self.assertIn('data-theme="dark"', release_dark)
            dark_preview = client.get("/preview/")
            self.assertIn(b'data-theme="dark"', dark_preview.data)
            dark_preview.close()

            light_theme_response = client.put(
                "/api/settings/theme",
                data={"csrf_token": csrf_token, "dark_mode": "off"},
                headers={"Origin": "http://localhost"},
                base_url="http://localhost",
            )
            self.assertEqual(light_theme_response.status_code, 200)
            self.assertFalse(light_theme_response.json["dark_mode"])
            self.assertTrue(light_theme_response.json["output_stale"])
            client.post("/api/build", data={"csrf_token": csrf_token})
            release_light = (root / "release/index.html").read_text(encoding="utf-8")
            self.assertIn('data-theme="light"', release_light)

            for index in range(35):
                slug = f"archive-entry-{index:02d}"
                (root / "content/posts" / f"2026-01-01-{slug}.txt").write_text(
                    "---\n"
                    "date: 2026-01-01\n"
                    "timestamp: '2026-01-01T00:00:00Z'\n"
                    f"slug: {slug}\n"
                    "status: draft\n"
                    f"title: Archive entry {index:02d}\n"
                    "items:\n"
                    "- type: text\n"
                    f"  text: Archive item {index:02d}\n"
                    "---\n",
                    encoding="utf-8",
                )
            first_post_page = client.get("/api/desktop/posts?offset=0")
            self.assertEqual(len(first_post_page.json["posts"]), 30)
            self.assertEqual(first_post_page.json["next_offset"], 30)
            second_post_page = client.get("/api/desktop/posts?offset=30")
            self.assertEqual(len(second_post_page.json["posts"]), 6)
            self.assertIsNone(second_post_page.json["next_offset"])
            searched_post_page = client.get("/api/desktop/posts?q=archive-entry-03")
            self.assertEqual(searched_post_page.json["total"], 1)
            self.assertEqual(searched_post_page.json["posts"][0]["slug"], "archive-entry-03")

if __name__ == "__main__":
    unittest.main()
