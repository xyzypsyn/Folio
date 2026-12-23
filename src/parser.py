import html
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor

from .frontmatter import (
    SourceError,
    parse_timestamp,
    require_text,
    split_source,
)
from .limits import MAX_MEDIA_ID
from .model import (
    AudioReference,
    ImageReference,
    MediaReference,
    Post,
    Subitem,
    YouTubeReference,
)
from .youtube import extract_youtube_video_id


HEADING_PATTERN = re.compile(r"^##[ \t]+(.+?)\s*$", re.MULTILINE)
IMAGE_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
MEDIA_FILENAME_PATTERN = re.compile(r"^[0-9]{5}\.[a-z0-9]+$")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
RENDERED_DOCUMENT_EXTENSIONS = {".md", ".markdown", ".txt"}
HTML_DOCUMENT_EXTENSIONS = {".htm", ".html"}
BROWSER_DOCUMENT_EXTENSIONS = HTML_DOCUMENT_EXTENSIONS | {".pdf"}
DOWNLOAD_DOCUMENT_EXTENSIONS = {
    ".azw", ".azw3", ".csv", ".doc", ".docm", ".docx", ".dot", ".dotx",
    ".epub", ".key", ".mobi", ".numbers", ".odp", ".ods", ".odt", ".ott",
    ".pages", ".ppt", ".pptm", ".pptx", ".rtf", ".xls", ".xlsm", ".xlsx",
}
DOCUMENT_EXTENSIONS = (
    RENDERED_DOCUMENT_EXTENSIONS
    | BROWSER_DOCUMENT_EXTENSIONS
    | DOWNLOAD_DOCUMENT_EXTENSIONS
)
SUBITEM_KINDS = {"gallery", "audio", "text", "document", "youtube"}
ALLOWED_DOCUMENT_TAGS = {
    "p", "br", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "b", "em", "i", "u", "blockquote", "code", "pre",
    "ul", "ol", "li", "dl", "dt", "dd", "table", "thead", "tbody",
    "tr", "th", "td", "div", "section", "article", "header", "footer",
    "main", "nav", "aside", "span", "a", "figure", "figcaption",
}
BLOCKED_DOCUMENT_TAGS = {"script", "style", "head", "iframe", "object", "embed"}


class SafeDocumentHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.blocked_depth = 0
        self.open_anchor_tags: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in BLOCKED_DOCUMENT_TAGS:
            self.blocked_depth += 1
            return
        if self.blocked_depth:
            return
        if tag not in ALLOWED_DOCUMENT_TAGS:
            return

        if tag == "a":
            href = dict(attrs).get("href", "")
            if isinstance(href, str):
                href = href.strip()
                scheme = urlsplit(href).scheme.lower()
                if (
                    scheme in {"", "http", "https", "mailto", "tel"}
                    and not href.startswith(("//", "\\"))
                    and not any(ord(char) < 32 for char in href)
                ):
                    self.parts.append(f'<a href="{html.escape(href, quote=True)}">')
                    self.open_anchor_tags.append(True)
                    return
            self.parts.append("<span>")
            self.open_anchor_tags.append(False)
            return

        if tag == "br":
            self.parts.append("<br>")
        else:
            self.parts.append(f"<{tag}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.blocked_depth and tag.lower() in ALLOWED_DOCUMENT_TAGS:
            self.parts.append("<br>" if tag.lower() == "br" else f"<{tag.lower()}>")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in BLOCKED_DOCUMENT_TAGS:
            if self.blocked_depth:
                self.blocked_depth -= 1
            return
        if self.blocked_depth:
            return
        if tag == "a":
            safe_anchor = self.open_anchor_tags.pop() if self.open_anchor_tags else False
            self.parts.append("</a>" if safe_anchor else "</span>")
        elif tag in ALLOWED_DOCUMENT_TAGS:
            if tag != "br":
                self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self.blocked_depth:
            self.parts.append(html.escape(data))


def render_document_html(source: Path) -> str:
    return sanitize_document_html(source.read_text(encoding="utf-8"))


def sanitize_document_html(source_html: str) -> str:
    parser = SafeDocumentHTMLParser()
    parser.feed(source_html)
    parser.close()
    return "".join(parser.parts)


class SafeContentTreeprocessor(Treeprocessor):
    def run(self, root):
        for element in root.iter():
            if element.tag == "a":
                href = element.get("href", "").strip()
                scheme = urlsplit(href).scheme.lower()
                unsafe = (
                    scheme not in {"", "http", "https", "mailto", "tel"}
                    or href.startswith(("//", "\\"))
                    or any(ord(char) < 32 for char in href)
                )
                if unsafe:
                    element.tag = "span"
                    element.attrib.clear()
            elif element.tag == "img":
                alt = element.get("alt", "")
                element.tag = "span"
                element.attrib.clear()
                element.text = alt
        return root


class SafeContentExtension(Extension):
    def extendMarkdown(self, md):
        md.treeprocessors.register(
            SafeContentTreeprocessor(md), "safe_content", 15
        )


def extract_named_section(body: str, name: str, source: Path) -> str:
    matches = list(HEADING_PATTERN.finditer(body))

    for index, match in enumerate(matches):
        if match.group(1).strip() == name:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
            section = body[match.end() : end].strip()
            if not section:
                raise SourceError(f"{source}: '## {name}' section is empty")
            return section

    raise SourceError(f"{source}: missing '## {name}' section")


def extract_optional_section(body: str, name: str) -> str:
    matches = list(HEADING_PATTERN.finditer(body))

    for index, match in enumerate(matches):
        if match.group(1).strip() == name:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
            return body[match.end() : end].strip()

    return ""


def extract_images(body: str, source: Path) -> tuple[ImageReference, ...]:
    images_section = extract_optional_section(body, "Images")
    image_references = []

    for alt, filename in IMAGE_PATTERN.findall(images_section):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", filename):
            raise SourceError(
                f"{source}: image filename '{filename}' is not a safe relative path"
            )
        if filename.startswith("/") or ".." in Path(filename).parts:
            raise SourceError(
                f"{source}: image filename '{filename}' must stay inside the media directories"
            )
        if not filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            raise SourceError(
                f"{source}: image '{filename}' has an unsupported extension"
            )

        image_references.append(
            ImageReference(alt=alt.strip() or "Post image", filename=filename)
        )

    return tuple(image_references)


def render_markdown(source_text: str) -> str:
    raw_html_pattern = re.compile(r"<[^>]*>")
    opening_fence_pattern = re.compile(
        r"^(?P<indent> {0,3})(?P<fence>`{3,}|~{3,})(?P<info>[^\r\n]*)(?:\r?\n|$)"
    )
    lines = source_text.splitlines(keepends=True)
    escaped_parts: list[str] = []
    plain_lines: list[str] = []

    def escape_raw_html(value: str) -> str:
        return raw_html_pattern.sub(
            lambda match: html.escape(match.group(0)),
            value,
        )

    def flush_plain_lines() -> None:
        if plain_lines:
            escaped_parts.append(escape_raw_html("".join(plain_lines)))
            plain_lines.clear()

    line_index = 0
    while line_index < len(lines):
        opening = opening_fence_pattern.match(lines[line_index])
        if not opening or (
            opening.group("fence").startswith("`") and "`" in opening.group("info")
        ):
            plain_lines.append(lines[line_index])
            line_index += 1
            continue

        flush_plain_lines()
        fence = opening.group("fence")
        closing_pattern = re.compile(
            rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*(?:\r?\n|$)"
        )
        end_index = line_index + 1
        while end_index < len(lines) and not closing_pattern.match(lines[end_index]):
            end_index += 1
        if end_index < len(lines):
            end_index += 1
        else:
            end_index = len(lines)
        escaped_parts.append("".join(lines[line_index:end_index]))
        line_index = end_index

    flush_plain_lines()
    escaped = "".join(escaped_parts)
    return markdown.markdown(
        escaped,
        extensions=["fenced_code", "tables", SafeContentExtension()],
    )


def _require_item_text(item: dict[str, object], key: str, source: Path) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SourceError(f"{source}: each item requires a non-empty '{key}'")
    return value.strip()


def _validate_media_filename(value: object, source: Path, kind: str) -> str:
    if not isinstance(value, str) or not MEDIA_FILENAME_PATTERN.fullmatch(value):
        raise SourceError(
            f"{source}: media filenames must use the format 00001.ext"
        )
    asset_number = int(value.split(".", 1)[0])
    if not 1 <= asset_number <= MAX_MEDIA_ID:
        raise SourceError(
            f"{source}: media IDs must be between 00001 and {MAX_MEDIA_ID:05d}"
        )

    extension = Path(value).suffix.lower()
    if kind == "image" and extension not in IMAGE_EXTENSIONS:
        raise SourceError(f"{source}: '{value}' is not a supported image")
    if kind == "audio" and extension != ".mp3":
        raise SourceError(f"{source}: '{value}' is not an MP3 file")
    if kind == "document" and extension not in DOCUMENT_EXTENSIONS:
        raise SourceError(f"{source}: '{value}' is not a supported document")
    return value


def parse_items(
    value: object,
    source: Path,
    *,
    render_text: bool = True,
) -> tuple[Subitem, ...]:
    if not isinstance(value, list) or not value:
        raise SourceError(f"{source}: 'items' must be a non-empty list")

    subitems = []
    for item in value:
        if not isinstance(item, dict):
            raise SourceError(f"{source}: every item must be a YAML mapping")

        kind = item.get("type")
        if not isinstance(kind, str) or kind not in SUBITEM_KINDS:
            raise SourceError(
                f"{source}: item 'type' must be gallery, audio, text, document, or youtube"
            )
        title_value = item.get("title", "")
        if title_value is None:
            title_value = ""
        if not isinstance(title_value, str):
            raise SourceError(f"{source}: item 'title' must be a string")
        title = title_value.strip()

        if kind == "gallery":
            raw_media = item.get("media")
            if not isinstance(raw_media, list) or not raw_media:
                raise SourceError(f"{source}: gallery items require a non-empty media list")
            media = []
            for entry in raw_media:
                if not isinstance(entry, dict):
                    raise SourceError(
                        f"{source}: gallery media entries must be YAML mappings"
                    )
                filename = _validate_media_filename(entry.get("file"), source, "image")
                alt = entry.get("alt", "")
                if not isinstance(alt, str):
                    raise SourceError(f"{source}: image 'alt' must be a string")
                media.append(MediaReference(filename=filename, alt=alt.strip()))
            subitems.append(
                Subitem(kind="gallery", title=title, media=tuple(media))
            )
        elif kind == "audio":
            raw_audio = item.get("media")
            if raw_audio is not None:
                if not isinstance(raw_audio, list) or not raw_audio:
                    raise SourceError(f"{source}: audio items require a non-empty media list")
                audio = []
                for entry in raw_audio:
                    if not isinstance(entry, dict):
                        raise SourceError(f"{source}: audio media entries must be YAML mappings")
                    filename = _validate_media_filename(entry.get("file"), source, "audio")
                    track_title = entry.get("title", "")
                    if track_title is None:
                        track_title = ""
                    if not isinstance(track_title, str):
                        raise SourceError(f"{source}: audio track title must be a string")
                    audio.append(AudioReference(filename=filename, title=track_title.strip()))
                subitems.append(
                    Subitem(kind="audio", title=title, audio=tuple(audio), filename=audio[0].filename)
                )
            else:
                filename = _validate_media_filename(item.get("file"), source, "audio")
                audio_title = title
                subitems.append(
                    Subitem(
                        kind="audio",
                        title="",
                        audio=(AudioReference(filename=filename, title=audio_title),),
                        filename=filename,
                    )
                )
        elif kind == "text":
            has_text = "text" in item
            has_html = "html" in item
            if has_text == has_html:
                raise SourceError(
                    f"{source}: text items require exactly one of 'text' or 'html'"
                )
            if has_html:
                content = _require_item_text(item, "html", source)
                text_html = sanitize_document_html(content) if render_text else ""
            else:
                content = _require_item_text(item, "text", source)
                text_html = render_markdown(content) if render_text else ""
            subitems.append(Subitem(kind="text", title=title, text_html=text_html))
        elif kind == "youtube":
            raw_videos = item.get("videos")
            if raw_videos is None:
                video_id = extract_youtube_video_id(item.get("video_id"), str(source))
                videos = (YouTubeReference(video_id=video_id),)
                group_title = title
            else:
                if not isinstance(raw_videos, list) or not raw_videos:
                    raise SourceError(f"{source}: YouTube items require a non-empty videos list")
                videos_list = []
                for entry in raw_videos:
                    if not isinstance(entry, dict):
                        raise SourceError(f"{source}: YouTube video entries must be YAML mappings")
                    video_id = extract_youtube_video_id(entry.get("video_id"), str(source))
                    video_title = entry.get("title", "")
                    if video_title is None:
                        video_title = ""
                    if not isinstance(video_title, str):
                        raise SourceError(f"{source}: YouTube video title must be a string")
                    videos_list.append(
                        YouTubeReference(video_id=video_id, title=video_title.strip())
                    )
                videos = tuple(videos_list)
                group_title = title
            subitems.append(
                Subitem(
                    kind="youtube",
                    title=group_title,
                    videos=videos,
                    youtube_id=videos[0].video_id,
                )
            )
        else:
            filename = _validate_media_filename(item.get("file"), source, "document")
            description = item.get("description", "")
            if description is None:
                description = ""
            if not isinstance(description, str):
                raise SourceError(f"{source}: document 'description' must be a string")
            subitems.append(
                Subitem(
                    kind="document",
                    title=title,
                    description=description.strip(),
                    filename=filename,
                )
            )

    return tuple(subitems)


def parse_post(source: Path, *, render_text: bool = True) -> Post:
    metadata, body = split_source(source.read_text(encoding="utf-8"), source)

    title_value = metadata.get("title", "")
    if title_value is None:
        title_value = ""
    if not isinstance(title_value, str):
        raise SourceError(f"{source}: 'title' must be a string")
    title = title_value.strip()
    slug = require_text(metadata, "slug", source)
    timestamp = parse_timestamp(metadata.get("timestamp"), metadata.get("date"), source)
    post_date = timestamp.date()

    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise SourceError(
            f"{source}: 'slug' may contain only lowercase letters, digits, and hyphens"
        )

    status = metadata.get("status", "draft")
    if not isinstance(status, str) or status not in {"published", "draft"}:
        raise SourceError(f"{source}: 'status' must be 'published' or 'draft'")

    summary_value = metadata.get("summary", "")
    if not isinstance(summary_value, str):
        raise SourceError(f"{source}: 'summary' must be a string")

    if "items" in metadata:
        subitems = parse_items(metadata["items"], source, render_text=render_text)
        short_form = ""
        long_form = ""
        images = ()
    else:
        short_form = extract_named_section(body, "Short form", source)
        long_form = extract_named_section(body, "Long form", source)
        images = extract_images(body, source)
        subitems = (
            Subitem(
                kind="text",
                title="Short form",
                text_html=render_markdown(short_form) if render_text else "",
            ),
            Subitem(
                kind="text",
                title="Long form",
                text_html=render_markdown(long_form) if render_text else "",
            ),
        )
        if images:
            subitems += (
                Subitem(
                    kind="gallery",
                    title="Images",
                    media=tuple(
                        MediaReference(filename=image.filename, alt=image.alt)
                        for image in images
                    ),
                ),
            )

    return Post(
        title=title,
        date=post_date,
        timestamp=timestamp,
        slug=slug,
        status=status,
        summary=summary_value.strip(),
        short_form=render_markdown(short_form) if render_text and short_form else "",
        long_form=render_markdown(long_form) if render_text and long_form else "",
        images=images,
        subitems=subitems,
    )
