from pathlib import Path
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

from .authoring import (
    create_post, get_post_history, get_post_record, restore_post_revision,
    update_post,
)
from .builder import build
from .config import load_config, output_directory
from .deployment import deploy_pages, validate_pages_target
from .frontmatter import SourceError
from .parser import parse_post
from .site_settings import project_settings
from .workspaces import initialize_author_project, remember_workspace, validate_author_project


def default_post_slug(title: str = "", timestamp: datetime | None = None) -> str:
    """Build a readable default slug ending in its UTC creation time."""
    moment = timestamp or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc).replace(microsecond=0)
    prefix = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "entry"
    suffix = moment.strftime("%Y-%m-%d-%H-%M-%S")
    return f"{prefix}-{suffix}"


def open_project(path: Path) -> Path:
    project = validate_author_project(path.expanduser().resolve())
    remember_workspace(project)
    return project


def create_project(path: Path) -> Path:
    """Create a site only in a new or empty user directory, then open it."""
    project = initialize_author_project(path)
    return open_project(project)


def list_posts(project: Path) -> list[dict[str, str]]:
    config = load_config(project)
    directory = project / config.get("paths", {}).get("posts", "content/posts")
    rows = []
    for source in sorted(directory.glob("*.txt"), reverse=True):
        try:
            post = parse_post(source)
        except (OSError, UnicodeError, SourceError):
            continue
        rows.append({
            "slug": post.slug,
            "title": post.title or post.slug,
            "status": post.status,
            "timestamp": post.timestamp.isoformat(timespec="minutes"),
        })
    return rows


def load_text_post(project: Path, slug: str) -> dict:
    record = get_post_record(project, slug)
    items = record["items"]
    record["desktop_editable"] = len(items) == 1 and items[0].get("type") == "text"
    if record["desktop_editable"]:
        record["desktop_text"] = items[0].get("text", "") or _plain_html(items[0].get("html", ""))
    else:
        record["desktop_text"] = "\n\n".join(_describe_item(item, index) for index, item in enumerate(items, 1))
    return record


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")


def _plain_html(value: str) -> str:
    parser = _PlainText()
    parser.feed(value)
    return "".join(parser.parts).strip()


def html_to_plain_text(value: str) -> str:
    return _plain_html(value)


def _describe_item(item: dict, index: int) -> str:
    kind = item.get("type", "unknown")
    label = "YouTube" if kind == "youtube" else kind.title()
    heading = f"Item {index} · {label}"
    title = item.get("title")
    if title:
        heading += f": {title}"
    if kind == "text":
        return f"{heading}\n\n{item.get('text', '')}"
    if kind == "gallery":
        media = item.get("media", [])
        lines = [f"{heading} ({len(media)} image(s))"]
        lines.extend(
            f"• {entry.get('file', 'image')} — {entry.get('alt') or 'No alt text'}"
            for entry in media
        )
        return "\n".join(lines)
    if kind == "audio" and item.get("media"):
        lines = [f"{heading} ({len(item['media'])} track(s))"]
        lines.extend(
            f"• {entry.get('file', 'audio')}"
            + (f" — {entry['title']}" if entry.get("title") else "")
            for entry in item["media"]
        )
        return "\n".join(lines)
    if kind in {"audio", "document"}:
        lines = [f"{heading}\nFile: {item.get('file', 'missing file reference')}"]
        description = item.get("description")
        if description:
            lines.append(f"Description: {description}")
        return "\n".join(lines)
    if kind == "youtube":
        videos = item.get("videos") or [{"video_id": item.get("video_id", "missing video ID")}]
        lines = [f"{heading} ({len(videos)} video(s))"]
        lines.extend(
            f"• {entry.get('video_id', 'missing video ID')}"
            + (f" — {entry['title']}" if entry.get("title") else "")
            for entry in videos
        )
        return "\n".join(lines)
    return heading


def save_text_post(
    project: Path, *,
    slug: str, title: str, summary: str, text: str,
    published: bool, existing: dict | None = None,
) -> Path:
    if not text.strip():
        raise SourceError("Post text cannot be empty")
    item = {"type": "text", "text": text}
    status = "published" if published else "draft"
    if existing is None:
        return create_post(
            project, title=title, slug=slug, summary=summary,
            status=status, items=[item],
        )
    if not existing.get("desktop_editable") or existing.get("slug") != slug:
        raise SourceError("This post cannot be edited in the native text editor")
    if existing["items"][0].get("title"):
        item["title"] = existing["items"][0]["title"]
    return update_post(
        project, slug=slug, title=title, summary=summary, status=status,
        timestamp=existing["timestamp"], items=[item],
        expected_revision=existing["_revision"],
    )


def save_rich_text_post(
    project: Path, *, slug: str, title: str, summary: str, html: str,
    published: bool, existing: dict | None = None,
) -> Path:
    item = {"type": "text", "html": html}
    if existing and existing.get("items") and existing["items"][0].get("title"):
        item["title"] = existing["items"][0]["title"]
    if existing is None:
        return create_post(
            project, title=title, slug=slug, summary=summary,
            status="published" if published else "draft", items=[item],
        )
    return update_post(
        project, slug=slug, title=title, summary=summary,
        status="published" if published else "draft",
        timestamp=existing["timestamp"], items=[item],
        expected_revision=existing["_revision"],
    )


def save_post_metadata(
    project: Path, *, title: str, summary: str, published: bool,
    existing: dict, items: list[dict] | None = None,
) -> Path:
    """Update post metadata without rewriting ordered text/media items."""
    if not existing.get("slug") or not isinstance(existing.get("items"), list):
        raise SourceError("Post data is incomplete; reload it before saving")
    return update_post(
        project,
        slug=existing["slug"],
        title=title,
        summary=summary,
        status="published" if published else "draft",
        timestamp=existing["timestamp"],
        items=existing["items"] if items is None else items,
        expected_revision=existing["_revision"],
    )


def create_post_items(
    project: Path, *, slug: str, title: str, summary: str,
    published: bool, items: list[dict],
) -> Path:
    return create_post(
        project,
        slug=slug,
        title=title,
        summary=summary,
        status="published" if published else "draft",
        items=items,
    )


def post_history(project: Path, slug: str) -> list[dict[str, str]]:
    return get_post_history(project, slug)


def restore_post(project: Path, slug: str, revision: str) -> Path:
    path, _ = restore_post_revision(project, slug=slug, revision=revision)
    return path


def project_media_path(project: Path, filename: str) -> Path:
    config = load_config(project)
    media_dir = project / config.get("paths", {}).get("media", "content/media")
    return media_dir / filename


def build_published(project: Path) -> Path:
    build(project)
    destination = output_directory(project, load_config(project)) / "index.html"
    if not destination.is_file():
        raise SourceError("Build did not create index.html")
    return destination


def deployment_target(project: Path) -> tuple[str, str] | None:
    settings = project_settings(project)
    if not settings["pages_enabled"]:
        return None
    return validate_pages_target(settings["project_name"], settings["branch"])


def deploy_published(project: Path) -> str:
    """Build and deploy the selected site after the GUI confirms the action."""
    if deployment_target(project) is None:
        raise SourceError("Configure a Cloudflare Pages project before deploying")
    return deploy_pages(project)
