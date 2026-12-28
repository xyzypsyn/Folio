import json
import os
import random
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from jinja2 import TemplateSyntaxError
from PIL import Image

from src import builder
from src.authoring import create_post, update_post
from src.builder import _prepare_image_output, build
from src.frontmatter import SourceError
from src.limits import MAX_DEPLOYED_FILE_BYTES, MAX_PROCESSED_IMAGE_BYTES
from src.parser import render_markdown as parser_render_markdown
from src.workspaces import initialize_author_project


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class BuilderTests(unittest.TestCase):
    @staticmethod
    def output_snapshot(output: Path) -> dict[str, bytes]:
        return {
            path.relative_to(output).as_posix(): path.read_bytes()
            for path in output.rglob("*")
            if path.is_file()
        }

    def test_build_rejects_post_changed_during_metadata_scan(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            create_post(
                root,
                slug="alpha",
                title="Alpha",
                status="published",
                timestamp="2026-12-20T00:00:00Z",
                items=[{"type": "text", "text": "Published text."}],
            )
            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(Path(temporary) / "cache")},
            ):
                build(root)
                output = root / "build"
                previous_output = {
                    path.relative_to(output).as_posix(): path.read_bytes()
                    for path in output.rglob("*")
                    if path.is_file()
                }
                original_parse = builder.parse_post
                marker = "ONLY_IN_THE_REVISED_DRAFT"
                edited = False

                def update_after_metadata_read(path: Path, **kwargs):
                    nonlocal edited
                    post = original_parse(path, **kwargs)
                    if kwargs.get("render_text") is False and not edited:
                        edited = True
                        update_post(
                            root,
                            slug="alpha",
                            title="New draft",
                            timestamp="2026-12-20T00:00:00Z",
                            status="draft",
                            summary="",
                            items=[{"type": "text", "text": marker}],
                        )
                    return post

                with patch.object(
                    builder,
                    "parse_post",
                    side_effect=update_after_metadata_read,
                ):
                    with self.assertRaisesRegex(
                        SourceError,
                        "post changed during the build",
                    ):
                        build(root)

                self.assertTrue(edited)
                self.assertEqual(
                    previous_output,
                    {
                        path.relative_to(output).as_posix(): path.read_bytes()
                        for path in output.rglob("*")
                        if path.is_file()
                    },
                )
                build(root)
                self.assertNotIn(
                    marker,
                    (output / "index.html").read_text(encoding="utf-8"),
                )

    def test_build_collision_with_another_generated_page_preserves_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(Path(temporary) / "cache")},
            ):
                build(root)
                output = root / "build"
                previous_output = self.output_snapshot(output)
                static_collision = root / "static/submit.html"
                static_collision.write_text("user static page", encoding="utf-8")

                with self.assertRaisesRegex(
                    SourceError,
                    r"static/submit\.html collides with a generated output file",
                ):
                    build(root)

                self.assertEqual(self.output_snapshot(output), previous_output)
                self.assertEqual(
                    static_collision.read_text(encoding="utf-8"),
                    "user static page",
                )
                self.assertFalse((root / "build.tmp").exists())

    def test_failed_template_render_preserves_previous_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    "sync_program_assets = true",
                    "sync_program_assets = false",
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"XDG_CACHE_HOME": str(Path(temporary) / "cache")},
            ):
                build(root)
                output = root / "build"
                previous_output = self.output_snapshot(output)
                (root / "templates/index.html.jinja").write_text(
                    "{% if %}", encoding="utf-8"
                )

                with self.assertRaises(TemplateSyntaxError):
                    build(root)

                self.assertEqual(self.output_snapshot(output), previous_output)
                self.assertFalse((root / "build.tmp").exists())

    def test_build_prepares_large_still_image_under_image_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.png"
            pixels = random.Random(41).randbytes(2200 * 1600 * 3)
            Image.frombytes("RGB", (2200, 1600), pixels).save(source)

            _filename, prepared = _prepare_image_output(source, root / "prepared")

            self.assertLessEqual(prepared.stat().st_size, MAX_PROCESSED_IMAGE_BYTES)
            with Image.open(prepared) as image:
                self.assertLessEqual(max(image.size), 2048)

    def test_build_reuses_unchanged_media_and_drops_unreferenced_media(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            media_dir = root / "content/media/vv"
            media_dir.mkdir(parents=True)
            shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
            shutil.copytree(PROJECT_ROOT / "static", root / "static")
            (root / "config.toml").write_text(
                '[site]\ntitle = "Cache test"\nlanguage = "en"\n'
                '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n'
                'templates = "templates"\nstatic = "static"\noutput = "build"\n',
                encoding="utf-8",
            )
            (root / "content/posts/2026-12-20-cache-entry.txt").write_text(
                "---\ndate: 2026-12-20\ntimestamp: '2026-12-20T12:00:00Z'\n"
                "slug: cache-entry\nstatus: published\nitems:\n"
                "- type: gallery\n  media:\n  - file: 00001.jpg\n    alt: test\n---\n",
                encoding="utf-8",
            )
            (root / "content/media/manifest.json").write_text(
                json.dumps(
                    {
                        "assets": [
                            {"file": "00001.jpg", "type": "image", "post": "cache-entry"}
                        ],
                        "last_allocated_id": 1,
                    }
                ),
                encoding="utf-8",
            )
            source = media_dir / "00001.jpg"
            Image.new("RGB", (80, 80), "red").save(source)

            with patch.dict("os.environ", {"XDG_CACHE_HOME": str(root / "cache")}):
                with patch(
                    "src.builder._prepare_image_output",
                    wraps=_prepare_image_output,
                ) as prepare_image:
                    self.assertEqual(build(root), (1, 0))
                    first_output = root / "build/vv/00001.jpg"
                    first_inode = first_output.stat().st_ino
                    self.assertEqual(prepare_image.call_count, 1)

                    self.assertEqual(build(root), (1, 0))
                    self.assertEqual(prepare_image.call_count, 1)
                    self.assertEqual((root / "build/vv/00001.jpg").stat().st_ino, first_inode)

                    Image.new("RGB", (80, 80), "green").save(media_dir / "00002.jpg")
                    (root / "content/posts/2026-12-20-cache-entry.txt").write_text(
                        "---\ndate: 2026-12-20\ntimestamp: '2026-12-20T12:00:00Z'\n"
                        "slug: cache-entry\nstatus: published\nitems:\n"
                        "- type: gallery\n  media:\n  - file: 00001.jpg\n    alt: test\n"
                        "  - file: 00002.jpg\n    alt: new\n---\n",
                        encoding="utf-8",
                    )
                    (root / "content/media/manifest.json").write_text(
                        json.dumps(
                            {
                                "assets": [
                                    {"file": "00001.jpg", "type": "image", "post": "cache-entry"},
                                    {"file": "00002.jpg", "type": "image", "post": "cache-entry"},
                                ],
                                "last_allocated_id": 2,
                            }
                        ),
                        encoding="utf-8",
                    )
                    self.assertEqual(build(root), (1, 0))
                    self.assertEqual(prepare_image.call_count, 2)
                    self.assertTrue((root / "build/vv/00002.jpg").is_file())

                    Image.new("RGB", (80, 80), "blue").save(source)
                    self.assertEqual(build(root), (1, 0))
                    self.assertEqual(prepare_image.call_count, 3)
                    with Image.open(root / "build/vv/00001.jpg") as image:
                        self.assertEqual(image.getpixel((20, 20))[2], 254)

                    (root / "content/posts/2026-12-20-cache-entry.txt").unlink()
                    self.assertEqual(build(root), (0, 0))
                    self.assertFalse((root / "build/vv/00001.jpg").exists())

    def test_build_reuses_unchanged_pages_and_renders_changed_archive_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            posts_dir = root / "content/posts"
            media_dir = root / "content/media/vv"
            posts_dir.mkdir(parents=True)
            media_dir.mkdir(parents=True)
            shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
            shutil.copytree(PROJECT_ROOT / "static", root / "static")
            (root / "config.toml").write_text(
                '[site]\ntitle = "Page cache test"\nlanguage = "en"\n'
                '[paths]\nposts = "content/posts"\nmedia = "content/media/vv"\n'
                'media_manifest = "content/media/manifest.json"\n'
                'templates = "templates"\nstatic = "static"\noutput = "build"\n',
                encoding="utf-8",
            )
            (root / "content/media/manifest.json").write_text(
                json.dumps({"assets": [], "last_allocated_id": 0}),
                encoding="utf-8",
            )
            for index in range(1, 22):
                slug = f"entry-{index:02d}"
                (posts_dir / f"2026-12-20-{slug}.txt").write_text(
                    "---\n"
                    f"title: Entry {index:02d}\n"
                    "date: 2026-12-20\n"
                    f"timestamp: '2026-12-20T00:00:{index:02d}Z'\n"
                    f"slug: {slug}\n"
                    "status: published\n"
                    "items:\n"
                    "- type: text\n"
                    f"  text: Body for entry {index:02d}\n"
                    "---\n",
                    encoding="utf-8",
                )

            with (
                patch.dict("os.environ", {"XDG_CACHE_HOME": str(root / "cache")}),
                patch(
                    "src.parser.render_markdown",
                    wraps=parser_render_markdown,
                ) as markdown_render,
            ):
                self.assertEqual(build(root), (21, 0))
                index_path = root / "build/index.html"
                submit_path = root / "build/submit.html"
                first_archive = root / "build/older-001.html"
                second_archive = root / "build/older-002.html"
                initial_inodes = {
                    path: path.stat().st_ino
                    for path in (index_path, submit_path, first_archive, second_archive)
                }
                self.assertEqual(markdown_render.call_count, 21)

                markdown_render.reset_mock()
                self.assertEqual(build(root), (21, 0))
                self.assertEqual(markdown_render.call_count, 0)
                self.assertEqual(
                    {path: path.stat().st_ino for path in initial_inodes},
                    initial_inodes,
                )

                before_copy_fallback = self.output_snapshot(root / "build")
                with patch.object(
                    builder.os,
                    "link",
                    side_effect=OSError("hard links unavailable"),
                ):
                    self.assertEqual(build(root), (21, 0))
                self.assertEqual(markdown_render.call_count, 0)
                self.assertEqual(
                    self.output_snapshot(root / "build"),
                    before_copy_fallback,
                )
                copied_inodes = {
                    path: path.stat().st_ino for path in initial_inodes
                }
                self.assertTrue(
                    all(
                        copied_inodes[path] != inode
                        for path, inode in initial_inodes.items()
                    )
                )
                initial_inodes = copied_inodes

                edited_post = posts_dir / "2026-12-20-entry-10.txt"
                edited_post.write_text(
                    edited_post.read_text(encoding="utf-8").replace(
                        "title: Entry 10", "title: Updated entry 10"
                    ),
                    encoding="utf-8",
                )
                markdown_render.reset_mock()
                self.assertEqual(build(root), (21, 0))
                self.assertEqual(markdown_render.call_count, 10)
                self.assertEqual(index_path.stat().st_ino, initial_inodes[index_path])
                self.assertEqual(submit_path.stat().st_ino, initial_inodes[submit_path])
                self.assertNotEqual(
                    first_archive.stat().st_ino,
                    initial_inodes[first_archive],
                )
                self.assertEqual(
                    second_archive.stat().st_ino,
                    initial_inodes[second_archive],
                )
                self.assertIn(
                    "Updated entry 10",
                    first_archive.read_text(encoding="utf-8"),
                )
                cached_result = self.output_snapshot(root / "build")
                builder._build_cache_path(root, root / "build").unlink()
                markdown_render.reset_mock()
                self.assertEqual(build(root), (21, 0))
                self.assertEqual(markdown_render.call_count, 21)
                self.assertEqual(self.output_snapshot(root / "build"), cached_result)

                config_path = root / "config.toml"
                config_path.write_text(
                    config_path.read_text(encoding="utf-8").replace(
                        "Page cache test", "Changed site title"
                    ),
                    encoding="utf-8",
                )
                markdown_render.reset_mock()
                self.assertEqual(build(root), (21, 0))
                self.assertEqual(markdown_render.call_count, 21)
                self.assertIn("Changed site title", index_path.read_text(encoding="utf-8"))

    def test_build_renders_uniform_items_and_copies_registered_media(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
            shutil.copytree(PROJECT_ROOT / "static", root / "static")
            (root / "config.toml").write_text(
                """[site]
title = "Test journal"
language = "en"
rss_enabled = true
email = "hello@example.test"
phone = "+1 555 010 1234"

[site.social]
instagram = "https://www.instagram.com/example/"
x = "https://x.com/example"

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
            post = """---
date: 2026-12-16
timestamp: 2026-12-16T16:30:23Z
slug: complete-entry
status: published
items:
  - type: text
    text: |
      Text content.
  - type: gallery
    title: Gallery
    media:
      - file: 00001.png
        alt: River
  - type: audio
    title: Recording
    file: 00002.mp3
  - type: document
    title: Long form
    description: Read the full article.
    file: 00003.html
  - type: document
    title: Plain text form
    file: 00004.txt
  - type: document
    title: Markdown form
    file: 00005.md
  - type: document
    title: PDF form
    file: 00006.pdf
---
"""
            (root / "content/posts/2026-12-16-entry.txt").write_text(
                post, encoding="utf-8"
            )
            (root / "content/posts/2026-12-15-entry.txt").write_text(
                """---
title: An earlier entry
date: 2026-12-15
slug: earlier-entry
status: published
---
## Short form
Short note.
## Long form
Long note.
""",
                encoding="utf-8",
            )
            (root / "content/posts/2026-12-14-draft.txt").write_text(
                """---
title: A draft
date: 2026-12-14
slug: unpublished-draft
status: draft
items:
  - type: document
    title: Draft attachment
    file: 00007.txt
---
## Short form
Draft note.
## Long form
Draft details.
""",
                encoding="utf-8",
            )
            for filename in ("00001.png", "00002.mp3"):
                (root / "content/media/vv" / filename).write_bytes(b"fixture")
            (root / "content/media/vv/00003.html").write_text(
                "<h3>Embedded document</h3><p>Rendered content.</p>"
                "<script>bad()</script>",
                encoding="utf-8",
            )
            (root / "content/media/vv/00004.txt").write_text(
                "**Plain text body**",
                encoding="utf-8",
            )
            (root / "content/media/vv/00005.md").write_text(
                "# Markdown source\n\n" + "A long Markdown paragraph. " * 80,
                encoding="utf-8",
            )
            (root / "content/media/vv/00006.pdf").write_bytes(
                b"%PDF-1.4\n% fixture\n%%EOF\n"
            )
            (root / "content/media/vv/00007.txt").write_text(
                "Draft-only attachment.", encoding="utf-8"
            )
            (root / "content/media/manifest.json").write_text(
                json.dumps(
                    {
                        "assets": [
                            {
                                "file": "00001.png",
                                "type": "image",
                                "title": "River",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00002.mp3",
                                "type": "audio",
                                "title": "Recording",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00003.html",
                                "type": "document",
                                "title": "Long form",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00004.txt",
                                "type": "document",
                                "title": "Plain text form",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00005.md",
                                "type": "document",
                                "title": "Markdown form",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00006.pdf",
                                "type": "document",
                                "title": "PDF form",
                                "post": "complete-entry",
                            },
                            {
                                "file": "00007.txt",
                                "type": "document",
                                "title": "Draft attachment",
                                "post": "unpublished-draft",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            self.assertEqual(build(root), (2, 1))
            self.assertFalse((root / "build/vv/00007.txt").exists())
            output = (root / "build/index.html").read_text(encoding="utf-8")
            newest_position = output.index('id="2026-12-16-complete-entry"')
            earlier_position = output.index('id="2026-12-15-earlier-entry"')
            self.assertLess(newest_position, earlier_position)
            self.assertIn('class="post-header"', output)
            self.assertIn('rel="alternate" type="application/rss+xml"', output)
            self.assertIn('class="site-rss-link" href="./z.xml"', output)
            self.assertLess(output.index('mailto:hello@example.test'), output.index('tel:'))
            self.assertLess(output.index('tel:'), output.index('class="site-rss-link"'))
            self.assertIn('class="post-header"', output[earlier_position:])
            site_styles = (root / "build/z.css").read_text(encoding="utf-8")
            self.assertIn("grid-template-columns: minmax(0, 1fr) auto", site_styles)
            titled_entry_start = output.index('id="2026-12-15-earlier-entry"')
            post_header_start = output.index('<header class="post-header">', titled_entry_start)
            post_header = output[post_header_start:].split("</header>", 1)[0]
            self.assertLess(post_header.index('class="post-title"'), post_header.index("<time"))
            self.assertNotIn("<details", output)
            self.assertIn('data-theme="light"', output)
            self.assertIn('aria-label="Social links"', output)
            self.assertIn('href="https://www.instagram.com/example/"', output)
            self.assertIn('class="site-social-icon"', output)
            self.assertNotIn('class="site-social-text"', output)
            self.assertIn('href="https://x.com/example"', output)
            self.assertIn(
                'href="mailto:hello@example.test" target="_blank"', output
            )
            self.assertIn(
                'href="tel:%2B1%20555%20010%201234" target="_blank"', output
            )
            self.assertNotIn("unpublished-draft", output)
            item_positions = [
                output.index('class="subitem subitem--text"'),
                output.index('class="subitem subitem--gallery"'),
                output.index('class="subitem subitem--audio"'),
                output.index('class="subitem subitem--document"'),
            ]
            self.assertEqual(item_positions, sorted(item_positions))
            self.assertIn(
                '>12-16-26 16:30:23 UTC</time>',
                output,
            )
            self.assertNotIn('<span class="post-title">A complete entry</span>', output)
            self.assertNotIn(">Note</h2>", output)
            self.assertIn('class="img-trigger"', output)
            self.assertIn('aria-haspopup="dialog"', output)
            self.assertNotIn("<figcaption>", output)
            self.assertIn('<dialog class="lightbox" id="lightbox"', output)
            self.assertNotIn('href="./submit.html">Submit</a>', output)
            submit_page = (root / "build/submit.html").read_text(encoding="utf-8")
            self.assertIn('href="https://x.com/example"', submit_page)
            self.assertIn('class="site-social-icon"', submit_page)
            self.assertNotIn('class="site-social-text"', submit_page)
            self.assertIn('id="submit-name"', submit_page)
            self.assertNotIn('id="submit-anonymous"', submit_page)
            self.assertNotIn('id="submit-discord-invite"', submit_page)
            self.assertNotIn('id="submit-other-links"', submit_page)
            self.assertNotIn('id="submit-spotify"', submit_page)
            self.assertIn('name="name" autocomplete="nickname" maxlength="100" placeholder="Anonymous"', submit_page)
            site_script = (root / "build/z.js").read_text(encoding="utf-8")
            self.assertIn('document.addEventListener("ended"', site_script)
            self.assertIn("next.play()", site_script)
            self.assertIn("Math.max(viewport.clientWidth - renderedWidth", site_script)
            self.assertIn("Math.max(viewport.clientHeight - renderedHeight", site_script)
            self.assertTrue((root / "functions/api/submit.js").is_file())
            self.assertIn('class="lightbox-zoom-level"', output)
            self.assertIn('id="lightbox-help"', output)
            self.assertNotIn('class="lightbox-open-original"', output)
            self.assertNotIn('href="./vv/00003.html" download', output)
            self.assertIn(
                'href="./vv/00003.html" target="_blank" rel="noopener noreferrer">'
                'Open original HTML</a>',
                output,
            )
            self.assertIn("Read the full article.", output)
            self.assertIn("Rendered content.", output)
            self.assertNotIn("bad()", output)
            self.assertIn("<strong>Plain text body</strong>", output)
            self.assertIn('href="./vv/00004.txt" target="_blank" rel="noopener noreferrer">Open TXT</a>', output)
            self.assertIn("document-content document-content--collapsed", output)
            self.assertIn('aria-expanded="false">Read more</button>', output)
            self.assertIn('href="./vv/00005.md" target="_blank" rel="noopener noreferrer">Open MD</a>', output)
            self.assertIn('href="./vv/00006.pdf" target="_blank" rel="noopener">Open PDF</a>', output)
            self.assertEqual(
                (root / "build/vv/00003.html").read_bytes(),
                (root / "content/media/vv/00003.html").read_bytes(),
            )
            self.assertEqual(
                (root / "build/vv/00004.txt").read_bytes(),
                (root / "content/media/vv/00004.txt").read_bytes(),
            )
            self.assertEqual(
                (root / "build/vv/00005.md").read_bytes(),
                (root / "content/media/vv/00005.md").read_bytes(),
            )
            self.assertEqual(
                (root / "build/vv/00006.pdf").read_bytes(),
                (root / "content/media/vv/00006.pdf").read_bytes(),
            )
            self.assertTrue((root / "build/vv/00001.png").is_file())
            self.assertTrue((root / "build/vv/00002.mp3").is_file())
            self.assertTrue((root / "build/z.js").is_file())
            feed_path = root / "build/z.xml"
            feed = ET.parse(feed_path).getroot()
            feed_items = feed.findall("./channel/item")
            self.assertEqual(len(feed_items), 2)
            self.assertEqual(
                [item.findtext("guid") for item in feed_items],
                ["folio:post:complete-entry", "folio:post:earlier-entry"],
            )
            self.assertNotIn("unpublished-draft", feed_path.read_text(encoding="utf-8"))
            self.assertIn(
                'class="site-rss-link" href="./z.xml"',
                (root / "build/submit.html").read_text(encoding="utf-8"),
            )
            submit_output = (root / "build/submit.html").read_text(encoding="utf-8")
            self.assertLess(
                submit_output.index('class="site-rss-link"'),
                submit_output.index('class="site-submit-link"'),
            )
            self.assertFalse((root / ".author-preview").exists())

            self.assertEqual(build(root, include_drafts=True), (2, 1))
            preview = (root / ".author-preview/index.html").read_text(
                encoding="utf-8"
            )
            self.assertIn("unpublished-draft", preview)
            self.assertLess(preview.index('tel:'), preview.index('class="site-rss-link"'))
            self.assertIn("Draft preview only", preview)
            self.assertEqual(
                (root / ".author-preview/vv/00007.txt").read_text(
                    encoding="utf-8"
                ),
                "Draft-only attachment.",
            )
            preview_feed = ET.parse(root / ".author-preview/z.xml").getroot()
            self.assertEqual(len(preview_feed.findall("./channel/item")), 2)
            self.assertNotIn(
                "unpublished-draft",
                (root / ".author-preview/z.xml").read_text(encoding="utf-8"),
            )
            self.assertNotIn("unpublished-draft", output)

            first_build = {
                path.relative_to(root / "build"): path.read_bytes()
                for path in (root / "build").rglob("*")
                if path.is_file()
            }
            self.assertEqual(build(root), (2, 1))
            second_build = {
                path.relative_to(root / "build"): path.read_bytes()
                for path in (root / "build").rglob("*")
                if path.is_file()
            }
            self.assertEqual(first_build, second_build)

            unregistered_media = root / "content/media/vv/00005.gif"
            unregistered_media.write_bytes(b"unregistered")
            with self.assertRaisesRegex(SourceError, "media file is missing from"):
                build(root)
            self.assertEqual(
                (root / "build/index.html").read_bytes(),
                first_build[Path("index.html")],
            )
            unregistered_media.unlink()

            config_path = root / "config.toml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8") + "\n[build]\nmax_files = 4\n",
                encoding="utf-8",
            )
            with self.assertRaises(SourceError):
                build(root)
            self.assertEqual(
                (root / "build/index.html").read_bytes(),
                first_build[Path("index.html")],
            )
            self.assertFalse((root / "build.tmp").exists())

            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    "max_files = 4", "max_files = 20000"
                ),
                encoding="utf-8",
            )
            boundary_media = root / "content/media/vv/00001.png"
            with boundary_media.open("wb") as handle:
                handle.truncate(MAX_PROCESSED_IMAGE_BYTES)
            self.assertEqual(build(root), (2, 1))
            self.assertEqual(
                (root / "build/vv/00001.png").stat().st_size,
                MAX_PROCESSED_IMAGE_BYTES,
            )
            boundary_index = (root / "build/index.html").read_bytes()

            with boundary_media.open("wb") as handle:
                handle.truncate(MAX_PROCESSED_IMAGE_BYTES + 1)
            with self.assertRaisesRegex(
                SourceError,
                "image exceeds the 5242880-byte processed-image limit",
            ):
                build(root)
            self.assertEqual(
                (root / "build/index.html").read_bytes(),
                boundary_index,
            )
            self.assertFalse((root / "build.tmp").exists())

    def test_build_opens_first_four_posts_and_closes_older_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "content/posts").mkdir(parents=True)
            (root / "content/media/vv").mkdir(parents=True)
            shutil.copytree(PROJECT_ROOT / "templates", root / "templates")
            shutil.copytree(PROJECT_ROOT / "static", root / "static")
            (root / "config.toml").write_text(
                """[site]
title = "Test journal"
language = "en"
dark_mode = true
monospace_font = true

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
            (root / "content/media/manifest.json").write_text(
                '{"assets": [], "last_allocated_id": 0}',
                encoding="utf-8",
            )
            for day in range(12, 17):
                (root / f"content/posts/2026-12-{day}-post.txt").write_text(
                    f"""---
title: Post {day}
date: 2026-12-{day}
slug: post-{day}
status: published
items:
  - type: text
    text: Body {day}
---
""",
                    encoding="utf-8",
                )

            self.assertEqual(build(root), (5, 0))
            output = (root / "build/index.html").read_text(encoding="utf-8")
            self.assertIn('data-theme="dark"', output)
            self.assertIn('data-font="monospace"', output)
            self.assertIn('id="2026-12-16-post-16"', output)
            pos_16 = output.index('id="2026-12-16-post-16"')
            pos_15 = output.index('id="2026-12-15-post-15"')
            pos_14 = output.index('id="2026-12-14-post-14"')
            pos_13 = output.index('id="2026-12-13-post-13"')
            pos_12 = output.index('id="2026-12-12-post-12"')
            self.assertLess(pos_16, pos_15)
            self.assertLess(pos_15, pos_14)
            self.assertLess(pos_14, pos_13)
            self.assertLess(pos_13, pos_12)
            self.assertNotIn("<details", output)

if __name__ == "__main__":
    unittest.main()
