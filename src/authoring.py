import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .config import load_config
from .frontmatter import SourceError, parse_timestamp, split_source
from .limits import MAX_DEPLOYED_FILE_BYTES, MAX_MEDIA_ID
from .media import load_manifest
from .parser import (
    DOCUMENT_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MEDIA_FILENAME_PATTERN,
    parse_post,
    render_markdown,
)
from .project_lock import serialize_project_mutation
from .youtube import extract_youtube_video_id


SLUG_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class RevisionConflict(SourceError):
    """Raised when an edit is based on an outdated post version."""


def _revision_for(source: Path) -> str:
    return hashlib.sha256(source.read_bytes()).hexdigest()


def _create_history_snapshot(
    project_root: Path,
    slug: str,
    source: Path,
    manifest_path: Path,
) -> Path:
    history_root = project_root / ".author-history"
    history_root.mkdir(exist_ok=True)
    history_dir = Path(tempfile.mkdtemp(prefix=f"{slug}-", dir=history_root))
    try:
        shutil.copy2(source, history_dir / source.name)
        if manifest_path.exists():
            shutil.copy2(manifest_path, history_dir / "manifest.json")
        metadata = {
            "revision": history_dir.name,
            "slug": slug,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "post_file": source.name,
            "manifest_present": manifest_path.exists(),
        }
        (history_dir / "revision.json").write_text(
            json.dumps(metadata, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        shutil.rmtree(history_dir, ignore_errors=True)
        raise
    return history_dir


def _read_manifest(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    if not path.exists():
        return {"assets": [], "last_allocated_id": 0}, {}
    try:
        manifest: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"{path}: unable to read media manifest: {exc}") from exc

    assets = load_manifest(path)
    if not isinstance(manifest, dict):
        raise SourceError(f"{path}: manifest must be a JSON object")
    manifest.setdefault("last_allocated_id", 0)
    return manifest, assets


def _asset_kind(path: Path) -> str:
    extension = path.suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        return "image"
    if extension == ".mp3":
        return "audio"
    if extension in DOCUMENT_EXTENSIONS:
        return "document"
    raise SourceError(f"{path}: unsupported media extension '{extension}'")


def _youtube_item_record(item: dict[str, Any], slug: str) -> dict[str, Any]:
    title = item.get("title", "")
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise SourceError("item 'title' must be a string")
    raw_videos = item.get("videos")
    if raw_videos is None:
        raw_videos = [{"video_id": item.get("video_id")}]
        group_title = title.strip()
    else:
        group_title = title.strip()
    if not isinstance(raw_videos, list) or not raw_videos:
        raise SourceError("YouTube items require at least one video")
    videos = []
    for entry in raw_videos:
        if not isinstance(entry, dict):
            raise SourceError("YouTube videos must be mappings")
        video_title = entry.get("title", "")
        if video_title is None:
            video_title = ""
        if not isinstance(video_title, str):
            raise SourceError("YouTube video titles must be strings")
        video_id = extract_youtube_video_id(
            entry.get("video_id", entry.get("video_url")),
            f"post '{slug}' YouTube item",
        )
        video = {"video_id": video_id}
        if video_title.strip():
            video["title"] = video_title.strip()
        videos.append(video)
    result = {"type": "youtube", "videos": videos}
    if group_title:
        result["title"] = group_title
    return result


def _allocate_media(
    item: dict[str, Any],
    post_slug: str,
    last_id: int,
) -> tuple[dict[str, Any], list[tuple[Path, str, dict[str, str]]], int]:
    kind = item.get("type")
    title = item.get("title", "")
    if title is None:
        title = ""
    if kind not in {"gallery", "audio", "document"}:
        raise SourceError("media item type must be gallery, audio, or document")
    if not isinstance(title, str):
        raise SourceError("item 'title' must be a string")
    title = title.strip()

    staged_assets: list[tuple[Path, str, dict[str, str]]] = []

    def assign(source_value: Any, expected_kind: str, alt: str = "") -> str:
        nonlocal last_id
        if not isinstance(source_value, (str, Path)):
            raise SourceError(f"{kind} media requires a source file path")
        source = Path(source_value).expanduser()
        if not source.is_file():
            raise SourceError(f"{source}: media source file does not exist")
        if _asset_kind(source) != expected_kind:
            raise SourceError(f"{source}: file type does not match {expected_kind}")
        size = source.stat().st_size
        if size > MAX_DEPLOYED_FILE_BYTES:
            raise SourceError(
                f"{source}: {size} bytes exceeds the "
                f"{MAX_DEPLOYED_FILE_BYTES}-byte deployment limit"
            )

        last_id += 1
        if last_id > MAX_MEDIA_ID:
            raise SourceError(
                f"media ID limit reached (00001 through {MAX_MEDIA_ID:05d})"
            )
        filename = f"{last_id:05d}{source.suffix.lower()}"
        if MEDIA_FILENAME_PATTERN.fullmatch(filename) is None:
            raise SourceError(f"{source}: media filenames must use the format 00001.ext")
        staged_assets.append(
            (
                source,
                filename,
                {
                    "file": filename,
                    "type": expected_kind,
                    "title": alt or title or filename,
                    "post": post_slug,
                },
            )
        )
        return filename

    item_copy = {"type": kind}
    if title:
        item_copy["title"] = title
    if kind == "gallery":
        media = item.get("media")
        if not isinstance(media, list) or not media:
            raise SourceError("gallery items require a non-empty media list")
        item_copy["media"] = []
        for entry in media:
            if not isinstance(entry, dict):
                raise SourceError("gallery media entries must be mappings")
            alt_value = entry.get("alt", "")
            if not isinstance(alt_value, str):
                raise SourceError("gallery image alt text must be a string")
            filename = assign(entry.get("path"), "image", alt_value.strip())
            item_copy["media"].append(
                {"file": filename, "alt": alt_value.strip()}
            )
    elif kind == "audio" and isinstance(item.get("media"), list):
        media = item["media"]
        if not media:
            raise SourceError("audio items require a non-empty media list")
        item_copy["media"] = []
        for entry in media:
            if not isinstance(entry, dict):
                raise SourceError("audio media entries must be mappings")
            track_title = entry.get("title", "")
            if track_title is None:
                track_title = ""
            if not isinstance(track_title, str):
                raise SourceError("audio track title must be a string")
            track_title = track_title.strip()
            filename = assign(entry.get("path"), "audio", track_title)
            audio_entry = {"file": filename}
            if track_title:
                audio_entry["title"] = track_title
            item_copy["media"].append(audio_entry)
    elif kind == "audio":
        item_copy["file"] = assign(item.get("path"), "audio")
    else:
        item_copy["file"] = assign(item.get("path"), "document")
        description = item.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str):
            raise SourceError("document 'description' must be a string")
        if description.strip():
            item_copy["description"] = description.strip()

    return item_copy, staged_assets, last_id


@serialize_project_mutation
def create_post(
    project_root: Path,
    *,
    title: str | None = None,
    slug: str,
    post_date: str | None = None,
    timestamp: str | datetime | None = None,
    status: str = "draft",
    summary: str = "",
    items: list[dict[str, Any]],
) -> Path:
    """Create a post and import its media as one rollback-capable operation.

    Text items accept either Markdown in ``text`` or clipboard HTML in ``html``.
    Gallery entries contain ``path`` and optional ``alt``; audio and document
    items contain a ``path``. Paths may be strings or pathlib.Path instances.
    """
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise SourceError("title must be a string")
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise SourceError("slug may contain only lowercase letters, digits, and hyphens")
    if post_date is not None and not isinstance(post_date, str):
        raise SourceError("date must use YYYY-MM-DD format")
    if timestamp is None and post_date is None:
        parsed_timestamp = datetime.now(timezone.utc).replace(microsecond=0)
    else:
        parsed_timestamp = parse_timestamp(
            timestamp,
            post_date,
            project_root / "new-post",
        )
    post_date = parsed_timestamp.date().isoformat()
    timestamp_text = parsed_timestamp.isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
    if not isinstance(status, str) or status not in {"published", "draft"}:
        raise SourceError("status must be 'published' or 'draft'")
    if not isinstance(summary, str):
        raise SourceError("summary must be a string")
    if not isinstance(items, list) or not items:
        raise SourceError("a post requires at least one item")

    config_path = project_root / "config.toml"
    configured_paths = (
        load_config(project_root).get("paths", {}) if config_path.exists() else {}
    )
    posts_dir = project_root / configured_paths.get("posts", "content/posts")
    media_dir = project_root / configured_paths.get("media", "content/media/vv")
    manifest_path = project_root / configured_paths.get(
        "media_manifest", "content/media/manifest.json"
    )
    posts_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)
    destination = posts_dir / f"{post_date}-{slug}.txt"
    if destination.exists():
        raise SourceError(f"{destination}: post file already exists")

    for existing_source in sorted(posts_dir.glob("*.txt")):
        if parse_post(existing_source).slug == slug:
            raise SourceError(f"{existing_source}: slug '{slug}' is already in use")

    manifest, registered_assets = _read_manifest(manifest_path)
    max_used_id = max(
        (int(filename.split(".", 1)[0]) for filename in registered_assets),
        default=0,
    )
    for source in media_dir.iterdir():
        if source.is_file() and (
            match := re.fullmatch(r"([0-9]{5})\.[A-Za-z0-9]+", source.name)
        ):
            max_used_id = max(max_used_id, int(match.group(1)))
    high_water = max(manifest.get("last_allocated_id", 0), max_used_id)

    normalized_items: list[dict[str, Any]] = []
    staged_assets: list[tuple[Path, str, dict[str, str]]] = []
    for item in items:
        if not isinstance(item, dict):
            raise SourceError("every post item must be a mapping")
        kind = item.get("type")
        if kind == "text":
            item_title = item.get("title", "")
            if item_title is None:
                item_title = ""
            if not isinstance(item_title, str):
                raise SourceError("item 'title' must be a string")
            has_text = "text" in item
            has_html = "html" in item
            if has_text == has_html:
                raise SourceError("text items require exactly one of 'text' or 'html'")
            key = "text" if has_text else "html"
            content = item[key]
            if not isinstance(content, str) or not content.strip():
                raise SourceError(f"text item '{key}' cannot be empty")
            normalized_item = {"type": "text", key: content}
            if item_title.strip():
                normalized_item["title"] = item_title.strip()
            normalized_items.append(normalized_item)
        elif kind == "youtube":
            normalized_items.append(_youtube_item_record(item, slug))
        else:
            normalized, imported, high_water = _allocate_media(item, slug, high_water)
            normalized_items.append(normalized)
            staged_assets.extend(imported)

    metadata = {
        "title": title.strip(),
        "date": post_date,
        "timestamp": timestamp_text,
        "slug": slug,
        "status": status,
        "summary": summary.strip(),
        "items": normalized_items,
    }
    if not metadata["title"]:
        del metadata["title"]
    post_text = f"---\n{yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True).strip()}\n---\n"

    manifest["last_allocated_id"] = high_water
    manifest_assets = manifest["assets"]
    manifest_assets.extend(asset for _, _, asset in staged_assets)
    staged_manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"

    stage_dir = Path(tempfile.mkdtemp(prefix=".authoring-", dir=project_root))
    try:
        stage_post = stage_dir / "post.txt"
        stage_manifest = stage_dir / "manifest.json"
        manifest_backup = stage_dir / "manifest.backup"
        stage_media_dir = stage_dir / "media"
        stage_media_dir.mkdir()
        stage_post.write_text(post_text, encoding="utf-8")
        stage_manifest.write_text(staged_manifest_text, encoding="utf-8")
        parse_post(stage_post)

        for source, filename, _ in staged_assets:
            staged_file = stage_media_dir / filename
            shutil.copyfile(source, staged_file)
            if staged_file.stat().st_size > MAX_DEPLOYED_FILE_BYTES:
                raise SourceError(
                    f"{source}: copied file exceeds the "
                    f"{MAX_DEPLOYED_FILE_BYTES}-byte deployment limit"
                )
            if (media_dir / filename).exists():
                raise SourceError(f"{media_dir / filename}: media ID is already in use")

        if manifest_path.exists():
            shutil.copy2(manifest_path, manifest_backup)
        committed_media: list[Path] = []
        manifest_committed = False
        post_committed = False
        try:
            for _, filename, _ in staged_assets:
                target = media_dir / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                staged_file = stage_media_dir / filename
                if target.exists():
                    raise SourceError(f"{target}: media ID is already in use")
                staged_file.replace(target)
                committed_media.append(target)
            stage_manifest.replace(manifest_path)
            manifest_committed = True
            stage_post.replace(destination)
            post_committed = True
        except Exception:
            if post_committed and destination.exists():
                destination.unlink()
            if manifest_committed:
                if manifest_backup.exists():
                    manifest_backup.replace(manifest_path)
                elif manifest_path.exists():
                    manifest_path.unlink()
            for path in committed_media:
                if path.exists():
                    path.unlink()
            raise
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    return destination


def _post_paths(project_root: Path) -> tuple[Path, Path, Path]:
    config_path = project_root / "config.toml"
    configured_paths = (
        load_config(project_root).get("paths", {}) if config_path.exists() else {}
    )
    return (
        project_root / configured_paths.get("posts", "content/posts"),
        project_root / configured_paths.get("media", "content/media/vv"),
        project_root
        / configured_paths.get("media_manifest", "content/media/manifest.json"),
    )


def _find_post(project_root: Path, slug: str) -> tuple[Path, Any]:
    posts_dir, _, _ = _post_paths(project_root)
    matches = []
    for source in sorted(posts_dir.glob("*.txt")):
        post = parse_post(source)
        if post.slug == slug:
            matches.append((source, post))
    if not matches:
        raise SourceError(f"post '{slug}' does not exist")
    if len(matches) > 1:
        raise SourceError(f"multiple post files use slug '{slug}'")
    return matches[0]


def _record_from_post(source: Path, post: Any) -> dict[str, Any]:
    metadata, _ = split_source(source.read_text(encoding="utf-8"), source)
    if "items" in metadata:
        items = []
        legacy_audio_group = None
        for item in metadata["items"]:
            if (
                isinstance(item, dict)
                and item.get("type") == "audio"
                and isinstance(item.get("file"), str)
                and "media" not in item
            ):
                track = {"file": item["file"]}
                if isinstance(item.get("title"), str) and item["title"].strip():
                    track["title"] = item["title"].strip()
                if legacy_audio_group is None:
                    legacy_audio_group = {"type": "audio", "media": []}
                    items.append(legacy_audio_group)
                legacy_audio_group["media"].append(track)
            else:
                items.append(item)
                legacy_audio_group = None
    else:
        items = []
        if post.short_form.strip():
            items.append(
                {"type": "text", "title": "Short form", "text": post.short_form}
            )
        if post.long_form.strip():
            items.append(
                {"type": "text", "title": "Long form", "text": post.long_form}
            )
        if post.images:
            items.append(
                {
                    "type": "gallery",
                    "title": "Images",
                    "media": [
                        {"file": image.filename, "alt": image.alt}
                        for image in post.images
                    ],
                }
            )

    return {
        "title": post.title,
        "slug": post.slug,
        "_revision": _revision_for(source),
        "timestamp": post.timestamp.isoformat(timespec="seconds").replace(
            "+00:00", "Z"
        ),
        "status": post.status,
        "summary": post.summary,
        "items": items,
    }


def get_post_record(project_root: Path, slug: str) -> dict[str, Any]:
    """Return an editable structured record for a post, converting legacy posts."""
    source, post = _find_post(project_root, slug)
    return _record_from_post(source, post)


def get_post_editor_record(project_root: Path, slug: str) -> dict[str, Any]:
    """Return a structured record with sanitized HTML suitable for the browser editor."""
    source, post = _find_post(project_root, slug)
    record = _record_from_post(source, post)
    metadata, _ = split_source(source.read_text(encoding="utf-8"), source)
    structured = "items" in metadata
    for index, item in enumerate(record["items"]):
        if item["type"] == "text":
            item["editor_format"] = "html" if "html" in item else "markdown"
            if structured:
                item["editor_html"] = post.subitems[index].text_html
            else:
                item["editor_html"] = render_markdown(item["text"])
        elif item["type"] == "youtube":
            if "videos" not in item:
                item["videos"] = [{"video_id": item.pop("video_id")}]
            for video in item["videos"]:
                video["video_url"] = f"https://www.youtube.com/watch?v={video.pop('video_id')}"
    return record


def _validate_existing_media(
    filename: Any,
    *,
    expected_kind: str,
    slug: str,
    media_dir: Path,
    registered_assets: dict[str, dict[str, str]],
) -> str:
    if (
        not isinstance(filename, str)
        or MEDIA_FILENAME_PATTERN.fullmatch(filename) is None
    ):
        raise SourceError(f"{filename!r}: media references must use an ID filename")
    registered = registered_assets.get(filename)
    if registered is None:
        raise SourceError(f"{filename}: media is not registered in the manifest")
    if registered["type"] != expected_kind or registered["post"] != slug:
        raise SourceError(f"{filename}: media type or post ownership does not match")
    if not (media_dir / filename).is_file():
        raise SourceError(f"{media_dir / filename}: media file does not exist")
    return filename


@serialize_project_mutation
def update_post(
    project_root: Path,
    *,
    slug: str,
    title: str | None = None,
    timestamp: str | datetime,
    status: str,
    summary: str,
    items: list[dict[str, Any]],
    expected_revision: str | None = None,
) -> Path:
    """Atomically update a post while preserving its slug and media ID history."""
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise SourceError("slug may contain only lowercase letters, digits, and hyphens")
    source, _ = _find_post(project_root, slug)
    if expected_revision is not None and _revision_for(source) != expected_revision:
        raise RevisionConflict(
            "The post changed since it was loaded; reload or export it before editing."
        )
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise SourceError("title must be a string")
    if not isinstance(summary, str):
        raise SourceError("summary must be a string")
    if not isinstance(status, str) or status not in {"published", "draft"}:
        raise SourceError("status must be 'published' or 'draft'")
    if not isinstance(items, list) or not items:
        raise SourceError("a post requires at least one item")

    parsed_timestamp = parse_timestamp(timestamp, None, source)
    posts_dir, media_dir, manifest_path = _post_paths(project_root)
    media_dir.mkdir(parents=True, exist_ok=True)
    manifest, registered_assets = _read_manifest(manifest_path)
    last_id = max(
        (int(filename.split(".", 1)[0]) for filename in registered_assets),
        default=0,
    )
    for existing in media_dir.iterdir():
        if existing.is_file() and (
            match := re.fullmatch(r"([0-9]{5})\.[A-Za-z0-9]+", existing.name)
        ):
            last_id = max(last_id, int(match.group(1)))
    last_id = max(last_id, manifest.get("last_allocated_id", 0))

    normalized_items: list[dict[str, Any]] = []
    staged_assets: list[tuple[Path, str, dict[str, str]]] = []
    for item in items:
        if not isinstance(item, dict):
            raise SourceError("every post item must be a mapping")
        kind = item.get("type")
        item_title = item.get("title", "")
        if item_title is None:
            item_title = ""
        if not isinstance(item_title, str):
            raise SourceError("item 'title' must be a string")
        item_title = item_title.strip()

        if kind == "text":
            has_text = "text" in item
            has_html = "html" in item
            if has_text == has_html:
                raise SourceError("text items require exactly one of 'text' or 'html'")
            key = "text" if has_text else "html"
            content = item[key]
            if not isinstance(content, str) or not content.strip():
                raise SourceError(f"text item '{key}' cannot be empty")
            normalized = {"type": "text", key: content}
            if item_title:
                normalized["title"] = item_title
            normalized_items.append(normalized)
            continue

        if kind == "youtube":
            normalized_items.append(_youtube_item_record(item, slug))
            continue

        if kind == "gallery":
            media = item.get("media")
            if not isinstance(media, list) or not media:
                raise SourceError("gallery items require a non-empty media list")
            normalized = {"type": "gallery", "media": []}
            for entry in media:
                if not isinstance(entry, dict):
                    raise SourceError("gallery media entries must be mappings")
                alt = entry.get("alt", "")
                if not isinstance(alt, str):
                    raise SourceError("gallery image alt text must be a string")
                alt = alt.strip()
                if "file" in entry and "path" not in entry:
                    filename = _validate_existing_media(
                        entry["file"],
                        expected_kind="image",
                        slug=slug,
                        media_dir=media_dir,
                        registered_assets=registered_assets,
                    )
                else:
                    temporary_item = {
                        "type": "gallery",
                        "title": item_title,
                        "media": [{"path": entry.get("path"), "alt": alt}],
                    }
                    imported, staged, last_id = _allocate_media(
                        temporary_item, slug, last_id
                    )
                    filename = imported["media"][0]["file"]
                    staged_assets.extend(staged)
                normalized["media"].append({"file": filename, "alt": alt})
        elif kind == "audio":
            raw_media = item.get("media")
            is_legacy_audio = raw_media is None
            if is_legacy_audio:
                raw_media = [{
                    "file": item.get("file"),
                    "path": item.get("path"),
                    "title": item_title,
                }]
            if not isinstance(raw_media, list) or not raw_media:
                raise SourceError("audio items require a non-empty media list")
            normalized = {"type": "audio", "media": []}
            if not is_legacy_audio and item_title:
                normalized["title"] = item_title
            for entry in raw_media:
                if not isinstance(entry, dict):
                    raise SourceError("audio media entries must be mappings")
                track_title = entry.get("title", "")
                if track_title is None:
                    track_title = ""
                if not isinstance(track_title, str):
                    raise SourceError("audio track title must be a string")
                track_title = track_title.strip()
                if "file" in entry and "path" not in entry:
                    filename = _validate_existing_media(
                        entry["file"],
                        expected_kind="audio",
                        slug=slug,
                        media_dir=media_dir,
                        registered_assets=registered_assets,
                    )
                else:
                    imported, staged, last_id = _allocate_media(
                        {"type": "audio", "title": track_title, "path": entry.get("path")},
                        slug,
                        last_id,
                    )
                    filename = imported["file"]
                    staged_assets.extend(staged)
                audio_entry = {"file": filename}
                if track_title:
                    audio_entry["title"] = track_title
                normalized["media"].append(audio_entry)
        elif kind == "document":
            if "file" in item and "path" not in item:
                filename = _validate_existing_media(
                    item["file"],
                    expected_kind="document",
                    slug=slug,
                    media_dir=media_dir,
                    registered_assets=registered_assets,
                )
            else:
                imported, staged, last_id = _allocate_media(item, slug, last_id)
                filename = imported["file"]
                staged_assets.extend(staged)
            normalized = {"type": kind, "file": filename}
            description = item.get("description", "")
            if description is None:
                description = ""
            if not isinstance(description, str):
                raise SourceError("document 'description' must be a string")
            if description.strip():
                normalized["description"] = description.strip()
        else:
            raise SourceError(f"unsupported post item type: {kind}")

        if item_title and kind != "audio":
            normalized["title"] = item_title
        normalized_items.append(normalized)

    timestamp_text = parsed_timestamp.isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
    metadata: dict[str, Any] = {
        "date": parsed_timestamp.date().isoformat(),
        "timestamp": timestamp_text,
        "slug": slug,
        "status": status,
        "summary": summary.strip(),
        "items": normalized_items,
    }
    if title.strip():
        metadata["title"] = title.strip()
    post_text = (
        f"---\n{yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True).strip()}\n---\n"
    )

    manifest["last_allocated_id"] = last_id
    manifest["assets"].extend(asset for _, _, asset in staged_assets)
    staged_manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    destination = posts_dir / f"{parsed_timestamp.date().isoformat()}-{slug}.txt"
    if destination != source and destination.exists():
        raise SourceError(f"{destination}: post file already exists")

    stage_dir = Path(tempfile.mkdtemp(prefix=".authoring-", dir=project_root))
    history_dir: Path | None = None
    try:
        stage_post = stage_dir / "post.txt"
        stage_manifest = stage_dir / "manifest.json"
        manifest_backup = stage_dir / "manifest.backup"
        stage_media_dir = stage_dir / "media"
        stage_media_dir.mkdir()
        stage_post.write_text(post_text, encoding="utf-8")
        stage_manifest.write_text(staged_manifest_text, encoding="utf-8")
        parse_post(stage_post)

        for media_source, filename, _ in staged_assets:
            staged_file = stage_media_dir / filename
            shutil.copyfile(media_source, staged_file)
            if staged_file.stat().st_size > MAX_DEPLOYED_FILE_BYTES:
                raise SourceError(
                    f"{media_source}: copied file exceeds the "
                    f"{MAX_DEPLOYED_FILE_BYTES}-byte deployment limit"
                )
            if (media_dir / filename).exists():
                raise SourceError(f"{media_dir / filename}: media ID is already in use")

        history_dir = _create_history_snapshot(
            project_root,
            slug,
            source,
            manifest_path,
        )
        if manifest_path.exists():
            shutil.copy2(manifest_path, manifest_backup)
        else:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)

        committed_media: list[Path] = []
        manifest_committed = False
        post_committed = False
        try:
            for _, filename, _ in staged_assets:
                target = media_dir / filename
                staged_file = stage_media_dir / filename
                if target.exists():
                    raise SourceError(f"{target}: media ID is already in use")
                staged_file.replace(target)
                committed_media.append(target)
            stage_manifest.replace(manifest_path)
            manifest_committed = True
            if (
                expected_revision is not None
                and _revision_for(source) != expected_revision
            ):
                raise RevisionConflict(
                    "The post changed while saving; reload or export it before editing."
                )
            stage_post.replace(destination)
            post_committed = True
            if destination != source:
                source.replace(history_dir / source.name)
        except Exception:
            if post_committed and destination.exists():
                destination.unlink()
            if manifest_committed:
                if manifest_backup.exists():
                    manifest_backup.replace(manifest_path)
                elif manifest_path.exists():
                    manifest_path.unlink()
            for path in committed_media:
                if path.exists():
                    path.unlink()
            raise
    except Exception:
        if history_dir is not None and history_dir.exists():
            shutil.rmtree(history_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    return destination


@serialize_project_mutation
def set_post_status(
    project_root: Path,
    *,
    slug: str,
    status: str,
    expected_revision: str | None = None,
) -> Path:
    """Update a post's published or draft status while preserving its content and history."""
    if not isinstance(status, str) or status not in {"published", "draft"}:
        raise SourceError("status must be 'published' or 'draft'")
    source, post = _find_post(project_root, slug)
    record = _record_from_post(source, post)
    if expected_revision is not None and record["_revision"] != expected_revision:
        raise RevisionConflict(
            "The post changed since it was loaded; reload before changing its status."
        )
    if record["status"] == status:
        return source
    return update_post(
        project_root,
        slug=record["slug"],
        title=record["title"],
        timestamp=record["timestamp"],
        status=status,
        summary=record["summary"],
        items=record["items"],
        expected_revision=record["_revision"],
    )


@serialize_project_mutation
def delete_post(project_root: Path, *, slug: str) -> tuple[Path, int]:
    """Delete a post, its owned media, and its saved revisions transactionally."""
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise SourceError("slug may contain only lowercase letters, digits, and hyphens")
    source, _ = _find_post(project_root, slug)
    if source.is_symlink():
        raise SourceError(f"{source}: refusing to delete a symbolic-link post")

    posts_dir, media_dir, manifest_path = _post_paths(project_root)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise SourceError(f"{manifest_path}: media manifest is missing or invalid")
    manifest, registered_assets = _read_manifest(manifest_path)
    owned_files = {
        filename
        for filename, asset in registered_assets.items()
        if asset["post"] == slug
    }

    for existing_source in sorted(posts_dir.glob("*.txt")):
        existing_post = parse_post(existing_source)
        if existing_post.slug == slug:
            continue
        for item in existing_post.subitems:
            if item.kind == "gallery":
                referenced_files = {media.filename for media in item.media}
            elif item.kind == "audio":
                referenced_files = {media.filename for media in item.audio}
            elif item.kind == "document":
                referenced_files = {item.filename}
            else:
                referenced_files = set()
            if owned_files.intersection(referenced_files):
                raise SourceError(
                    f"{existing_post.slug}: references media owned by '{slug}'; "
                    "refusing to delete shared or mismatched media"
                )

    paths_to_remove = [source]
    for filename in sorted(owned_files):
        media_path = media_dir / filename
        if media_path.is_symlink():
            raise SourceError(f"{media_path}: refusing to delete a symbolic-link asset")
        if media_path.exists():
            if not media_path.is_file():
                raise SourceError(f"{media_path}: media asset is not a regular file")
            paths_to_remove.append(media_path)

    history_root = project_root / ".author-history"
    if history_root.is_symlink():
        raise SourceError(f"{history_root}: refusing to modify a symbolic-link history")
    history_revisions = get_post_history(project_root, slug)
    history_paths = [
        history_root / revision["revision"] for revision in history_revisions
    ]
    paths_to_remove.extend(history_paths)

    updated_manifest = dict(manifest)
    updated_manifest["assets"] = [
        asset for asset in manifest["assets"] if asset.get("post") != slug
    ]
    stage_directories: dict[Path, Path] = {}
    moved_paths: list[tuple[Path, Path]] = []
    manifest_installed = False

    def stage_for(parent: Path) -> Path:
        parent = parent.resolve()
        if parent not in stage_directories:
            stage_parent = parent.parent
            if os.stat(parent).st_dev != os.stat(stage_parent).st_dev:
                stage_parent = parent
            try:
                stage = tempfile.mkdtemp(
                    prefix=".authoring-delete-",
                    dir=stage_parent,
                )
            except PermissionError:
                if stage_parent == parent:
                    raise
                stage = tempfile.mkdtemp(
                    prefix=".authoring-delete-",
                    dir=parent,
                )
            stage_directories[parent] = Path(stage)
        return stage_directories[parent]

    try:
        manifest_stage = stage_for(manifest_path.parent)
        staged_manifest = manifest_stage / "manifest.new"
        with staged_manifest.open("w", encoding="utf-8") as handle:
            json.dump(updated_manifest, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())

        for index, path in enumerate(paths_to_remove):
            staged_path = stage_for(path.parent) / f"item-{index}"
            path.replace(staged_path)
            moved_paths.append((path, staged_path))

        manifest_backup = manifest_stage / "manifest.backup"
        manifest_path.replace(manifest_backup)
        moved_paths.append((manifest_path, manifest_backup))
        staged_manifest.replace(manifest_path)
        manifest_installed = True
    except Exception as exc:
        rollback_errors = []
        if manifest_installed and manifest_path.exists():
            try:
                manifest_path.unlink()
            except OSError as rollback_error:
                rollback_errors.append(str(rollback_error))
        for original, staged in reversed(moved_paths):
            if staged.exists():
                try:
                    staged.replace(original)
                except OSError as rollback_error:
                    rollback_errors.append(str(rollback_error))
        if rollback_errors:
            raise SourceError(
                f"Unable to delete '{slug}' and rollback failed: "
                + "; ".join(rollback_errors)
            ) from exc
        for stage in stage_directories.values():
            shutil.rmtree(stage)
        raise

    try:
        for stage in stage_directories.values():
            shutil.rmtree(stage)
    except OSError as exc:
        raise SourceError(
            f"Deleted '{slug}' and its media, but could not remove staged backup "
            f"{stage}: {exc}"
        ) from exc
    return source, len(owned_files)


def get_post_history(project_root: Path, slug: str) -> list[dict[str, str]]:
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise SourceError("slug may contain only lowercase letters, digits, and hyphens")
    history_root = project_root / ".author-history"
    if not history_root.exists():
        return []

    revisions = []
    for history_dir in history_root.glob(f"{slug}-*"):
        if not history_dir.is_dir() or history_dir.is_symlink():
            continue
        post_files = sorted(history_dir.glob("*.txt"))
        if len(post_files) != 1:
            raise SourceError(f"{history_dir}: revision must contain one post file")
        post = parse_post(post_files[0])
        if post.slug != slug:
            raise SourceError(f"{history_dir}: revision belongs to another post")

        metadata_path = history_dir / "revision.json"
        if metadata_path.exists():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SourceError(
                    f"{metadata_path}: unable to read revision info"
                ) from exc
            if not isinstance(metadata, dict) or metadata.get("slug") != slug:
                raise SourceError(f"{metadata_path}: revision metadata is invalid")
            created_at = metadata.get("created_at")
            if not isinstance(created_at, str):
                raise SourceError(f"{metadata_path}: revision time is invalid")
        else:
            created_at = datetime.fromtimestamp(
                history_dir.stat().st_mtime,
                tz=timezone.utc,
            ).isoformat(timespec="seconds")

        revisions.append(
            {
                "revision": history_dir.name,
                "created_at": created_at,
                "title": post.title or post.slug,
                "timestamp": post.timestamp.isoformat(timespec="seconds"),
                "post_file": post_files[0].name,
            }
        )
    return sorted(revisions, key=lambda value: value["created_at"], reverse=True)


@serialize_project_mutation
def restore_post_revision(
    project_root: Path,
    *,
    slug: str,
    revision: str,
) -> tuple[Path, str]:
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise SourceError("slug may contain only lowercase letters, digits, and hyphens")
    if (
        not isinstance(revision, str)
        or Path(revision).name != revision
        or not revision.startswith(f"{slug}-")
    ):
        raise SourceError("revision ID is invalid")

    history_root = project_root / ".author-history"
    revision_dir = history_root / revision
    if revision_dir.is_symlink() or not revision_dir.is_dir():
        raise SourceError(f"revision '{revision}' does not exist")
    if revision_dir.resolve().parent != history_root.resolve():
        raise SourceError("revision path is outside the history directory")
    history = get_post_history(project_root, slug)
    if not any(entry["revision"] == revision for entry in history):
        raise SourceError(f"revision '{revision}' does not exist")

    snapshot_files = sorted(revision_dir.glob("*.txt"))
    if len(snapshot_files) != 1:
        raise SourceError(f"{revision_dir}: revision must contain one post file")
    snapshot_post = parse_post(snapshot_files[0])
    snapshot_text = snapshot_files[0].read_text(encoding="utf-8")
    posts_dir, media_dir, manifest_path = _post_paths(project_root)
    media_dir.mkdir(parents=True, exist_ok=True)
    current_source, _ = _find_post(project_root, slug)
    destination = posts_dir / f"{snapshot_post.date.isoformat()}-{slug}.txt"
    if destination != current_source and destination.exists():
        raise SourceError(f"{destination}: post file already exists")

    snapshot_manifest_path = revision_dir / "manifest.json"
    restored_manifest, restored_assets = _read_manifest(snapshot_manifest_path)
    current_manifest, current_assets = _read_manifest(manifest_path)
    known_files = set(restored_assets)
    restored_manifest["assets"].extend(
        asset
        for asset in current_manifest["assets"]
        if asset["file"] not in known_files
    )
    max_file_id = max(
        (
            int(match.group(1))
            for existing in media_dir.iterdir()
            if existing.is_file()
            and (match := re.fullmatch(r"([0-9]{5})\.[A-Za-z0-9]+", existing.name))
        ),
        default=0,
    )
    restored_manifest["last_allocated_id"] = max(
        restored_manifest.get("last_allocated_id", 0),
        current_manifest.get("last_allocated_id", 0),
        max_file_id,
    )

    for subitem in snapshot_post.subitems:
        if subitem.kind == "gallery":
            for media in subitem.media:
                _validate_existing_media(
                    media.filename,
                    expected_kind="image",
                    slug=slug,
                    media_dir=media_dir,
                    registered_assets={**current_assets, **restored_assets},
                )
        elif subitem.kind == "audio":
            for media in subitem.audio:
                _validate_existing_media(
                    media.filename,
                    expected_kind="audio",
                    slug=slug,
                    media_dir=media_dir,
                    registered_assets={**current_assets, **restored_assets},
                )
        elif subitem.kind == "document":
            _validate_existing_media(
                subitem.filename,
                expected_kind="document",
                slug=slug,
                media_dir=media_dir,
                registered_assets={**current_assets, **restored_assets},
            )

    stage_dir = Path(tempfile.mkdtemp(prefix=".authoring-restore-", dir=project_root))
    history_dir: Path | None = None
    try:
        stage_post = stage_dir / "post.txt"
        stage_manifest = stage_dir / "manifest.json"
        manifest_backup = stage_dir / "manifest.backup"
        stage_post.write_text(snapshot_text, encoding="utf-8")
        stage_manifest.write_text(
            json.dumps(restored_manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        parse_post(stage_post)
        _read_manifest(stage_manifest)

        history_dir = _create_history_snapshot(
            project_root,
            slug,
            current_source,
            manifest_path,
        )
        if manifest_path.exists():
            shutil.copy2(manifest_path, manifest_backup)
        else:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)

        manifest_committed = False
        post_committed = False
        try:
            stage_manifest.replace(manifest_path)
            manifest_committed = True
            stage_post.replace(destination)
            post_committed = True
            if destination != current_source:
                current_source.replace(history_dir / current_source.name)
        except Exception:
            if post_committed and destination.exists():
                destination.unlink()
            if manifest_committed:
                if manifest_backup.exists():
                    manifest_backup.replace(manifest_path)
                elif manifest_path.exists():
                    manifest_path.unlink()
            raise
    except Exception:
        if history_dir is not None and history_dir.exists():
            shutil.rmtree(history_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    return destination, history_dir.name


def audit_media(project_root: Path) -> list[dict[str, str]]:
    posts_dir, media_dir, manifest_path = _post_paths(project_root)
    _, registered_assets = _read_manifest(manifest_path)
    posts = [parse_post(source) for source in sorted(posts_dir.glob("*.txt"))]
    post_slugs = {post.slug for post in posts}
    references: dict[str, list[tuple[str, str]]] = {}
    for post in posts:
        for item in post.subitems:
            if item.kind == "gallery":
                items = [(media.filename, "image") for media in item.media]
            elif item.kind == "audio":
                items = [(media.filename, "audio") for media in item.audio]
            elif item.kind == "document":
                items = [(item.filename, "document")]
            else:
                items = []
            for filename, kind in items:
                if MEDIA_FILENAME_PATTERN.fullmatch(filename):
                    references.setdefault(filename, []).append((post.slug, kind))

    findings: list[dict[str, str]] = []
    actual_files = (
        {path.name for path in media_dir.iterdir() if path.is_file()}
        if media_dir.exists()
        else set()
    )
    for filename in sorted(actual_files - registered_assets.keys()):
        findings.append(
            {
                "code": "unregistered-file",
                "file": filename,
                "message": f"{filename} exists in the media directory but is not registered.",
            }
        )
    for filename, asset in sorted(registered_assets.items()):
        if filename not in actual_files:
            findings.append(
                {
                    "code": "missing-file",
                    "file": filename,
                    "message": f"{filename} is registered but its media file is missing.",
                }
            )
        if asset["post"] not in post_slugs:
            findings.append(
                {
                    "code": "missing-owner",
                    "file": filename,
                    "message": f"{filename} is owned by missing post '{asset['post']}'.",
                }
            )
        if filename not in references:
            findings.append(
                {
                    "code": "unreferenced",
                    "file": filename,
                    "message": f"{filename} is registered but not referenced by a post.",
                }
            )
    for filename, post_references in sorted(references.items()):
        asset = registered_assets.get(filename)
        if asset is None:
            findings.append(
                {
                    "code": "unregistered-reference",
                    "file": filename,
                    "message": (
                        f"Post '{post_references[0][0]}' references "
                        f"unregistered {filename}."
                    ),
                }
            )
            continue
        for slug, kind in post_references:
            if asset["post"] != slug or asset["type"] != kind:
                findings.append(
                    {
                        "code": "ownership-mismatch",
                        "file": filename,
                        "message": (
                            f"Post '{slug}' references {filename} as {kind}, but the "
                            f"manifest assigns it to '{asset['post']}' as {asset['type']}."
                        ),
                    }
                )
    return sorted(findings, key=lambda finding: (finding["file"], finding["code"]))
