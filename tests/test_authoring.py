import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src import authoring
from src.authoring import (
    audit_media,
    create_post,
    delete_post,
    get_post_editor_record,
    get_post_history,
    get_post_record,
    restore_post_revision,
    update_post,
)
from src.builder import build
from src.frontmatter import SourceError
from src.limits import MAX_DEPLOYED_FILE_BYTES
from src.parser import parse_post
from src.workspaces import initialize_author_project


class AuthoringTests(unittest.TestCase):
    def test_concurrent_update_and_create_preserve_media_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = initialize_author_project(Path(temporary) / "Journal")
            document = root.parent / "attachment.txt"
            document.write_text("Concurrent attachment", encoding="utf-8")
            create_post(
                root,
                slug="text-save",
                post_date="2026-12-15",
                items=[{"type": "text", "text": "Original text."}],
            )

            manifest_read = authoring._read_manifest
            manifest_loaded = threading.Event()
            release_update = threading.Event()
            update_errors: list[BaseException] = []
            child_started = root.parent / "child-started"

            def pause_after_manifest_read(path: Path):
                result = manifest_read(path)
                if threading.current_thread().name == "text-save":
                    manifest_loaded.set()
                    if not release_update.wait(5):
                        raise TimeoutError(
                            "Concurrent-save test synchronization timed out"
                        )
                return result

            def save_text() -> None:
                try:
                    update_post(
                        root,
                        slug="text-save",
                        timestamp="2026-12-15T00:00:00Z",
                        status="draft",
                        summary="",
                        items=[{"type": "text", "text": "Updated text."}],
                    )
                except BaseException as exc:
                    update_errors.append(exc)

            command = [
                sys.executable,
                "-c",
                (
                    "import sys; from pathlib import Path; "
                    "from src.authoring import create_post; "
                    "Path(sys.argv[3]).write_text('started'); "
                    "create_post(Path(sys.argv[1]), slug='document-save', "
                    "post_date='2026-12-16', "
                    "items=[{'type': 'document', 'path': Path(sys.argv[2])}])"
                ),
                str(root),
                str(document),
                str(child_started),
            ]
            with patch("src.authoring._read_manifest", side_effect=pause_after_manifest_read):
                update_thread = threading.Thread(target=save_text, name="text-save")
                update_thread.start()
                self.assertTrue(
                    manifest_loaded.wait(3),
                    "text update did not reach manifest read",
                )
                create_process = subprocess.Popen(
                    command,
                    cwd=Path(__file__).resolve().parents[1],
                )
                try:
                    deadline = time.monotonic() + 5
                    while not child_started.exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertTrue(
                        child_started.exists(), "separate process did not start"
                    )
                    with self.assertRaises(subprocess.TimeoutExpired):
                        create_process.wait(timeout=0.3)
                finally:
                    release_update.set()
                update_thread.join(5)
                self.assertFalse(update_thread.is_alive(), "text update did not finish")
                self.assertEqual(create_process.wait(timeout=8), 0)

            self.assertEqual(update_errors, [])
            text_record = get_post_record(root, "text-save")
            document_record = get_post_record(root, "document-save")
            self.assertEqual(text_record["items"][0]["text"], "Updated text.")
            self.assertEqual(document_record["items"][0]["file"], "00001.txt")
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["last_allocated_id"], 1)
            self.assertEqual(
                [(asset["file"], asset["post"]) for asset in manifest["assets"]],
                [("00001.txt", "document-save")],
            )
            self.assertEqual(audit_media(root), [])

            build(root)

    def test_delete_post_removes_owned_media_history_and_manifest_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "photo.png"
            photo.write_bytes(b"image")
            source = create_post(
                root,
                title="Remove me",
                slug="remove-me",
                timestamp="2026-12-15T12:00:00Z",
                status="published",
                items=[
                    {"type": "text", "text": "Post body."},
                    {
                        "type": "gallery",
                        "media": [{"path": photo, "alt": "Photo"}],
                    },
                ],
            )
            updated = update_post(
                root,
                slug="remove-me",
                title="Remove me",
                timestamp="2026-12-16T12:00:00Z",
                status="published",
                summary="",
                items=[
                    {"type": "text", "text": "Updated body."},
                    {
                        "type": "gallery",
                        "media": [{"file": "00001.png", "alt": "Photo"}],
                    },
                ],
            )
            self.assertFalse(source.exists())
            self.assertEqual(len(get_post_history(root, "remove-me")), 1)

            deleted_source, media_count = delete_post(root, slug="remove-me")

            self.assertEqual(deleted_source, updated)
            self.assertEqual(media_count, 1)
            self.assertFalse(updated.exists())
            self.assertFalse((root / "content/media/vv/00001.png").exists())
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["assets"], [])
            self.assertEqual(manifest["last_allocated_id"], 1)
            self.assertEqual(get_post_history(root, "remove-me"), [])
            self.assertEqual(audit_media(root), [])

    def test_delete_post_refuses_media_referenced_by_another_post(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "photo.png"
            photo.write_bytes(b"image")
            create_post(
                root,
                slug="media-owner",
                post_date="2026-12-15",
                items=[{"type": "gallery", "media": [{"path": photo}]}],
            )
            other_post = create_post(
                root,
                slug="other-post",
                post_date="2026-12-16",
                items=[{"type": "text", "text": "Other post."}],
            )
            other_post.write_text(
                """---
title: Other post
slug: other-post
timestamp: 2026-12-16T00:00:00Z
status: draft
items:
  - type: gallery
    media:
      - file: 00001.png
        alt: Shared
---
""",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(SourceError, "references media owned"):
                delete_post(root, slug="media-owner")

            self.assertTrue(other_post.exists())
            self.assertTrue((root / "content/media/vv/00001.png").exists())

    def test_update_post_moves_record_and_preserves_media_ids_with_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "photo.png"
            photo.write_bytes(b"image")
            original = create_post(
                root,
                title="Before",
                slug="editable",
                timestamp="2026-12-15T12:00:00Z",
                items=[
                    {"type": "text", "text": "Original text."},
                    {
                        "type": "gallery",
                        "media": [{"path": photo, "alt": "Old alt"}],
                    },
                ],
            )
            edited = update_post(
                root,
                slug="editable",
                title="After",
                timestamp="2026-12-16T12:30:00Z",
                status="published",
                summary="Updated summary.",
                items=[
                    {"type": "text", "text": "Revised text."},
                    {
                        "type": "gallery",
                        "media": [{"file": "00001.png", "alt": "New alt"}],
                    },
                ],
            )

            self.assertEqual(edited.name, "2026-12-16-editable.txt")
            self.assertFalse(original.exists())
            post = parse_post(edited)
            self.assertEqual(post.title, "After")
            self.assertEqual(post.status, "published")
            self.assertEqual(post.subitems[0].text_html, "<p>Revised text.</p>")
            self.assertEqual(post.subitems[1].media[0].filename, "00001.png")
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["last_allocated_id"], 1)
            self.assertEqual(manifest["assets"][0]["post"], "editable")
            history = list((root / ".author-history").iterdir())
            self.assertEqual(len(history), 1)
            self.assertTrue((history[0] / original.name).is_file())
            editor_record = get_post_editor_record(root, "editable")
            self.assertIn("<p>Revised text.</p>", editor_record["items"][0]["editor_html"])

    def test_update_post_imports_new_media_without_reusing_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.png"
            second = root / "second.png"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            create_post(
                root,
                slug="media-edit",
                post_date="2026-12-15",
                items=[{"type": "gallery", "media": [{"path": first}]}],
            )

            update_post(
                root,
                slug="media-edit",
                timestamp="2026-12-15T00:00:00Z",
                status="draft",
                summary="",
                items=[
                    {
                        "type": "gallery",
                        "media": [
                            {"file": "00001.png", "alt": ""},
                            {"path": second, "alt": "Second"},
                        ],
                    }
                ],
            )

            self.assertTrue((root / "content/media/vv/00001.png").is_file())
            self.assertTrue((root / "content/media/vv/00002.png").is_file())
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["last_allocated_id"], 2)

    def test_update_post_rejects_media_owned_by_another_post(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "photo.png"
            photo.write_bytes(b"image")
            create_post(
                root,
                slug="first-owner",
                post_date="2026-12-15",
                items=[{"type": "gallery", "media": [{"path": photo}]}],
            )
            target = create_post(
                root,
                slug="second-owner",
                post_date="2026-12-16",
                items=[{"type": "text", "text": "Untouched."}],
            )
            original_text = target.read_text(encoding="utf-8")

            with self.assertRaisesRegex(SourceError, "ownership does not match"):
                update_post(
                    root,
                    slug="second-owner",
                    timestamp="2026-12-16T00:00:00Z",
                    status="draft",
                    summary="",
                    items=[
                        {
                            "type": "gallery",
                            "media": [{"file": "00001.png", "alt": ""}],
                        }
                    ],
                )

            self.assertEqual(target.read_text(encoding="utf-8"), original_text)
            self.assertFalse((root / ".author-history").exists())

    def test_revision_restore_keeps_new_media_registered_and_ids_unreused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.png"
            second = root / "second.png"
            third = root / "third.png"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            third.write_bytes(b"third")
            create_post(
                root,
                title="Original",
                slug="restore-me",
                post_date="2026-12-15",
                items=[
                    {"type": "text", "text": "Original text."},
                    {"type": "gallery", "media": [{"path": first}]},
                ],
            )
            update_post(
                root,
                slug="restore-me",
                title="Edited",
                timestamp="2026-12-16T00:00:00Z",
                status="draft",
                summary="",
                items=[
                    {"type": "text", "text": "Edited text."},
                    {
                        "type": "gallery",
                        "media": [
                            {"file": "00001.png"},
                            {"path": second},
                        ],
                    },
                ],
            )
            revision = get_post_history(root, "restore-me")[0]["revision"]

            restored, current_revision = restore_post_revision(
                root,
                slug="restore-me",
                revision=revision,
            )

            restored_post = parse_post(restored)
            self.assertEqual(restored_post.title, "Original")
            self.assertEqual(restored_post.subitems[0].text_html, "<p>Original text.</p>")
            self.assertEqual(restored_post.subitems[1].media[0].filename, "00001.png")
            self.assertTrue((root / ".author-history" / current_revision).is_dir())
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["last_allocated_id"], 2)
            self.assertEqual(
                [asset["file"] for asset in manifest["assets"]],
                ["00001.png", "00002.png"],
            )
            update_post(
                root,
                slug="restore-me",
                timestamp="2026-12-15T00:00:00Z",
                status="draft",
                summary="",
                items=[{"type": "gallery", "media": [{"path": third}]}],
            )
            latest = parse_post(next((root / "content/posts").glob("*-restore-me.txt")))
            self.assertEqual(latest.subitems[0].media[0].filename, "00003.png")

    def test_update_post_rejects_outdated_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            create_post(
                root,
                title="Original",
                slug="versioned",
                post_date="2026-12-16",
                items=[{"type": "text", "text": "Original text."}],
            )
            old_revision = get_post_record(root, "versioned")["_revision"]
            update_post(
                root,
                slug="versioned",
                title="Changed",
                timestamp="2026-12-16T00:00:00Z",
                status="draft",
                summary="",
                items=[{"type": "text", "text": "Changed text."}],
            )

            with self.assertRaisesRegex(SourceError, "changed since it was loaded"):
                update_post(
                    root,
                    slug="versioned",
                    title="Stale write",
                    timestamp="2026-12-16T00:00:00Z",
                    status="draft",
                    summary="",
                    items=[{"type": "text", "text": "Stale text."}],
                    expected_revision=old_revision,
                )
            current = parse_post(next((root / "content/posts").glob("*.txt")))
            self.assertEqual(current.title, "Changed")

    def test_media_audit_reports_unregistered_and_unreferenced_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo = root / "photo.png"
            photo.write_bytes(b"registered")
            create_post(
                root,
                slug="audited",
                post_date="2026-12-16",
                items=[{"type": "gallery", "media": [{"path": photo}]}],
            )
            update_post(
                root,
                slug="audited",
                timestamp="2026-12-16T00:00:00Z",
                status="draft",
                summary="",
                items=[{"type": "text", "text": "No media now."}],
            )
            (root / "content/media/vv/99999.png").write_bytes(b"unregistered")

            findings = audit_media(root)

            self.assertEqual(
                {finding["code"] for finding in findings},
                {"unregistered-file", "unreferenced"},
            )

    def test_create_post_imports_multiple_files_and_sanitizes_pasted_html(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            photo_one = root / "photo one.png"
            photo_two = root / "photo two.jpg"
            recording = root / "recording.mp3"
            photo_one.write_bytes(b"png")
            photo_two.write_bytes(b"jpg")
            recording.write_bytes(b"mp3")

            destination = create_post(
                root,
                title="Imported post",
                slug="imported-post",
                post_date="2026-12-16",
                items=[
                    {
                        "type": "text",
                        "title": "Pasted content",
                        "html": (
                            "<p><strong>Bold</strong> <u>underlined</u></p>"
                            "<pre><code>copied code</code></pre>"
                            "<script>unsafe()</script>"
                        ),
                    },
                    {
                        "type": "gallery",
                        "title": "Photos",
                        "media": [
                            {"path": photo_one, "alt": "First photo"},
                            {"path": photo_two, "alt": "Second photo"},
                        ],
                    },
                    {
                        "type": "audio",
                        "title": "Recording",
                        "path": recording,
                    },
                ],
            )

            post = parse_post(destination)
            self.assertIn("<strong>Bold</strong>", post.subitems[0].text_html)
            self.assertIn("<u>underlined</u>", post.subitems[0].text_html)
            self.assertIn("<pre><code>copied code</code></pre>", post.subitems[0].text_html)
            self.assertNotIn("unsafe()", post.subitems[0].text_html)
            self.assertEqual(
                [media.filename for media in post.subitems[1].media],
                ["00001.png", "00002.jpg"],
            )
            self.assertEqual(post.subitems[2].filename, "00003.mp3")
            manifest = json.loads(
                (root / "content/media/manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["last_allocated_id"], 3)
            self.assertEqual(len(manifest["assets"]), 3)
            self.assertTrue((root / "content/media/vv/00001.png").is_file())
            self.assertTrue((root / "content/media/vv/00002.jpg").is_file())
            self.assertTrue((root / "content/media/vv/00003.mp3").is_file())

    def test_deleted_media_id_is_not_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first_photo = root / "first.png"
            second_photo = root / "second.png"
            first_photo.write_bytes(b"first")
            second_photo.write_bytes(b"second")

            create_post(
                root,
                title="First",
                slug="first",
                post_date="2026-12-15",
                items=[
                    {
                        "type": "gallery",
                        "title": "Photo",
                        "media": [{"path": first_photo}],
                    }
                ],
            )
            manifest_path = root / "content/media/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["assets"] = []
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            (root / "content/media/vv/00001.png").unlink()

            second_post = create_post(
                root,
                title="Second",
                slug="second",
                post_date="2026-12-16",
                items=[
                    {
                        "type": "gallery",
                        "title": "Photo",
                        "media": [{"path": second_photo}],
                    }
                ],
            )

            self.assertEqual(
                parse_post(second_post).subitems[0].media[0].filename,
                "00002.png",
            )

    def test_post_and_item_titles_are_optional_and_timestamp_is_kept(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            destination = create_post(
                root,
                slug="untitled-entry",
                timestamp="2026-12-16T17:05:06Z",
                items=[
                    {"type": "text", "text": "Text without an item title."},
                ],
            )

            post = parse_post(destination)
            self.assertEqual(post.title, "")
            self.assertEqual(post.timestamp.isoformat(), "2026-12-16T17:05:06+00:00")
            self.assertEqual(post.subitems[0].title, "")

    def test_oversized_media_is_rejected_before_files_are_added(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            oversized = root / "large.png"
            with oversized.open("wb") as handle:
                handle.truncate(MAX_DEPLOYED_FILE_BYTES + 1)

            with self.assertRaisesRegex(
                SourceError,
                f"{MAX_DEPLOYED_FILE_BYTES}-byte deployment limit",
            ):
                create_post(
                    root,
                    title="Too large",
                    slug="too-large",
                    post_date="2026-12-16",
                    items=[
                        {
                            "type": "gallery",
                            "title": "Large photo",
                            "media": [{"path": oversized}],
                        }
                    ],
                )

            self.assertFalse((root / "content/media/vv/00001.png").exists())
            self.assertFalse((root / "content/posts/2026-12-16-too-large.txt").exists())

    def test_invalid_later_attachment_does_not_commit_earlier_attachment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_photo = root / "photo.png"
            invalid_file = root / "notes.md"
            valid_photo.write_bytes(b"png")
            invalid_file.write_text("not media", encoding="utf-8")

            with self.assertRaises(SourceError):
                create_post(
                    root,
                    title="Invalid import",
                    slug="invalid-import",
                    post_date="2026-12-16",
                    items=[
                        {
                            "type": "gallery",
                            "title": "Photos",
                            "media": [{"path": valid_photo}],
                        },
                        {
                            "type": "audio",
                            "title": "Invalid audio",
                            "path": invalid_file,
                        },
                    ],
                )

            media_dir = root / "content/media/vv"
            self.assertFalse(any(media_dir.iterdir()))
            self.assertFalse((root / "content/media/manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
