import hashlib
import os
import shutil
import tempfile
import threading
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import replace
from email.utils import format_datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageOps

from .config import load_config, output_directory
from .frontmatter import SourceError
from .image_import import MAX_WEB_IMAGE_DIMENSION
from .limits import MAX_DEPLOYED_FILE_BYTES, MAX_PROCESSED_IMAGE_BYTES
from .media import load_manifest
from .parser import (
    MEDIA_FILENAME_PATTERN,
    IMAGE_EXTENSIONS,
    HTML_DOCUMENT_EXTENSIONS,
    RENDERED_DOCUMENT_EXTENSIONS,
    parse_post,
    render_markdown,
    sanitize_document_html,
)
from .site_branding import render_logo_assets
from .site_links import site_social_links


_BUILD_LOCK = threading.RLock()


@contextmanager
def build_transaction():
    """Hold the shared build lock across a multi-step site replacement."""
    with _BUILD_LOCK:
        yield


MANAGED_SITE_ASSETS = (
    (Path("templates/index.html.jinja"), "template"),
    (Path("templates/submit.html.jinja"), "template"),
    (Path("templates/_post.html.jinja"), "template"),
    (Path("templates/rss.xml.jinja"), "template"),
    (Path("templates/_social_links.html.jinja"), "template"),
    (Path("static/z.css"), "static"),
    (Path("static/z.js"), "static"),
    (Path("static/submit.js"), "static"),
    (Path("functions/api/submit.js"), "function"),
)

INITIAL_POST_COUNT = 5
ARCHIVE_BATCH_SIZE = 10
WEB_IMAGE_RECOMPRESS_BYTES = 2 * 1024 * 1024


def _prepare_image_output(source: Path, temporary_dir: Path) -> tuple[str, Path]:
    """Keep source media untouched while preparing still images for web output."""
    extension = source.suffix.lower()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as image:
                if getattr(image, "n_frames", 1) > 1:
                    if source.stat().st_size > MAX_PROCESSED_IMAGE_BYTES:
                        raise SourceError(
                            f"{source.name}: animated GIF exceeds the "
                            f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
                        )
                    return source.name, source
                image_format = image.format
                image.verify()
            with Image.open(source) as image:
                needs_orientation = image.getexif().get(274, 1) not in (None, 1)
                prepared = ImageOps.exif_transpose(image).copy()
    except SourceError:
        raise
    except Exception as exc:
        # Existing projects may contain files with image extensions that the
        # builder historically copied as-is. Preserve that behavior; only
        # valid images can be resized or recompressed here.
        return source.name, source

    needs_resize = max(prepared.size) > MAX_WEB_IMAGE_DIMENSION
    needs_recompress = source.stat().st_size > WEB_IMAGE_RECOMPRESS_BYTES
    if not needs_resize and not needs_recompress and not needs_orientation:
        if source.stat().st_size > MAX_PROCESSED_IMAGE_BYTES:
            raise SourceError(
                f"{source.name}: image exceeds the "
                f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
            )
        return source.name, source

    prepared.thumbnail(
        (MAX_WEB_IMAGE_DIMENSION, MAX_WEB_IMAGE_DIMENSION),
        Image.Resampling.LANCZOS,
    )
    temporary_dir.mkdir(parents=True, exist_ok=True)
    destination = temporary_dir / source.name
    if extension in {".jpg", ".jpeg"}:
        prepared.convert("RGB").save(
            destination,
            format="JPEG",
            quality=86,
            optimize=True,
            progressive=True,
        )
    elif extension == ".png":
        prepared.save(destination, format="PNG", optimize=True, compress_level=9)
    elif extension == ".webp":
        has_alpha = "A" in prepared.getbands() or "transparency" in prepared.info
        prepared.convert("RGBA" if has_alpha else "RGB").save(
            destination, format="WEBP", quality=86, method=6
        )
    elif extension == ".gif" and image_format == "GIF":
        prepared.save(destination, format="GIF", optimize=True)
    else:
        return source.name, source
    while (
        destination.stat().st_size > MAX_PROCESSED_IMAGE_BYTES
        and max(prepared.size) > 1024
    ):
        prepared = prepared.resize(
            (max(1, int(prepared.width * 0.85)), max(1, int(prepared.height * 0.85))),
            Image.Resampling.LANCZOS,
        )
        if extension in {".jpg", ".jpeg"}:
            prepared.convert("RGB").save(
                destination, format="JPEG", quality=76, optimize=True, progressive=True
            )
        elif extension == ".png":
            prepared.save(destination, format="PNG", optimize=True, compress_level=9)
        elif extension == ".webp":
            has_alpha = "A" in prepared.getbands() or "transparency" in prepared.info
            prepared.convert("RGBA" if has_alpha else "RGB").save(
                destination, format="WEBP", quality=72, method=6
            )
        elif extension == ".gif" and image_format == "GIF":
            prepared.save(destination, format="GIF", optimize=True)
    if destination.stat().st_size > MAX_PROCESSED_IMAGE_BYTES:
        destination.unlink(missing_ok=True)
        raise SourceError(
            f"{source.name}: processed image exceeds the "
            f"{MAX_PROCESSED_IMAGE_BYTES}-byte limit"
        )
    return destination.name, destination


def _rss_date(timestamp: datetime) -> str:
    return format_datetime(timestamp.astimezone(timezone.utc), usegmt=True)


def _sync_program_site_assets(
    project_root: Path,
    templates_dir: Path,
    static_dir: Path,
) -> None:
    program_root = Path(__file__).resolve().parents[1]
    backups_dir = project_root / ".author-managed-backups"

    for source_relative, target_kind in MANAGED_SITE_ASSETS:
        source = program_root / source_relative
        if target_kind == "function":
            target = project_root / source_relative
        else:
            target_base = templates_dir if target_kind == "template" else static_dir
            target = target_base / source_relative.name
        if source.resolve() == target.resolve():
            continue
        if not source.is_file():
            raise SourceError(f"{source}: program-managed site asset is missing")

        source_bytes = source.read_bytes()
        current_bytes = target.read_bytes() if target.is_file() else None
        if current_bytes == source_bytes:
            continue

        if current_bytes is not None:
            digest = hashlib.sha256(current_bytes).hexdigest()[:12]
            backup = backups_dir / f"{source_relative.as_posix()}.{digest}.bak"
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)

        target.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target.parent,
                prefix=f".{target.name}.",
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                handle.write(source_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            shutil.copystat(source, temporary_path)
            os.replace(temporary_path, target)
        except OSError as exc:
            raise SourceError(
                f"{target}: unable to update program-managed site asset: {exc}"
            ) from exc
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

    overrides = static_dir / "site-overrides.css"
    if not overrides.exists():
        static_dir.mkdir(parents=True, exist_ok=True)
        overrides.write_text(
            "/* Add site-specific CSS here. This file is preserved by program updates. */\n",
            encoding="utf-8",
        )


def build(
    project_root: Path,
    *,
    include_drafts: bool = False,
    empty_site: bool = False,
    empty_message: str | None = None,
) -> tuple[int, int]:
    """Serialize builds so concurrent desktop editors cannot clobber temp output."""
    with _BUILD_LOCK:
        return _build_unlocked(
            project_root,
            include_drafts=include_drafts,
            empty_site=empty_site,
            empty_message=empty_message,
        )


def _build_unlocked(
    project_root: Path,
    *,
    include_drafts: bool = False,
    empty_site: bool = False,
    empty_message: str | None = None,
) -> tuple[int, int]:
    if empty_site and include_drafts:
        raise ValueError("an empty site cannot include drafts")
    if empty_message is not None and not isinstance(empty_message, str):
        raise SourceError("empty-site message must be text")
    if empty_message is not None and len(empty_message) > 2000:
        raise SourceError("empty-site message must be 2000 characters or fewer")
    config = load_config(project_root)
    site_config = config.get("site")
    if not isinstance(site_config, dict):
        raise SourceError("config.toml: 'site' must be a table")
    dark_mode = site_config.get("dark_mode", False)
    if not isinstance(dark_mode, bool):
        raise SourceError("config.toml: site.dark_mode must be a boolean")
    monospace_font = site_config.get("monospace_font", False)
    if not isinstance(monospace_font, bool):
        raise SourceError("config.toml: site.monospace_font must be a boolean")
    social_links = site_social_links(site_config)
    posts_dir = project_root / config["paths"]["posts"]
    templates_dir = project_root / config["paths"]["templates"]
    static_dir = project_root / config["paths"]["static"]
    build_config = config.get("build", {})
    if not isinstance(build_config, dict):
        raise SourceError("config.toml: 'build' must be a table")
    sync_program_assets = build_config.get("sync_program_assets", True)
    if not isinstance(sync_program_assets, bool):
        raise SourceError("config.toml: build.sync_program_assets must be a boolean")
    if sync_program_assets:
        _sync_program_site_assets(project_root, templates_dir, static_dir)
    output_dir = (
        (project_root / ".author-preview").resolve()
        if include_drafts
        else output_directory(project_root, config)
    )
    media_dir = project_root / config["paths"]["media"]
    legacy_images_dir = project_root / config["paths"].get("images", "content/media/images")
    manifest_path = project_root / config["paths"]["media_manifest"]

    all_posts = (
        []
        if empty_site
        else [parse_post(source) for source in sorted(posts_dir.glob("*.txt"))]
    )
    slugs = [post.slug for post in all_posts]
    if len(slugs) != len(set(slugs)):
        raise SourceError(f"{posts_dir}: duplicate post slugs are not allowed")

    all_posts.sort(key=lambda post: (post.timestamp, post.slug), reverse=True)
    published_posts = [post for post in all_posts if post.status == "published"]
    drafts = len(all_posts) - len(published_posts)
    posts_to_render = all_posts if include_drafts else published_posts
    media_manifest = {} if empty_site else load_manifest(manifest_path)

    if not empty_site:
        for path in media_dir.iterdir():
            if not path.is_file():
                raise SourceError(f"{path}: media assets must be files directly in this directory")
            if not MEDIA_FILENAME_PATTERN.fullmatch(path.name):
                raise SourceError(f"{path}: media filenames must use the format 00001.ext")
            if path.name not in media_manifest:
                raise SourceError(f"{path}: media file is missing from {manifest_path}")

        for filename in media_manifest:
            if not (media_dir / filename).is_file():
                raise FileNotFoundError(f"{media_dir / filename} listed in {manifest_path}")

    temporary_dir = output_dir.with_name(output_dir.name + ".tmp")
    if temporary_dir.exists():
        shutil.rmtree(temporary_dir)
    temporary_dir.mkdir(parents=True)

    try:
        references: dict[str, Path] = {}
        for post in all_posts:
            for subitem in post.subitems:
                if subitem.kind == "gallery":
                    names = [(image.filename, "image") for image in subitem.media]
                elif subitem.kind == "audio":
                    audio_files = subitem.audio or (subitem,)
                    names = [
                        (media.filename, "audio") for media in audio_files
                    ]
                elif subitem.kind == "document":
                    names = [(subitem.filename, "document")]
                else:
                    names = []

                for filename, kind in names:
                    if MEDIA_FILENAME_PATTERN.fullmatch(filename):
                        registered = media_manifest.get(filename)
                        if registered is None:
                            raise SourceError(
                                f"{post.slug}: '{filename}' is missing from {manifest_path}"
                            )
                        if registered["type"] != kind or registered["post"] != post.slug:
                            raise SourceError(
                                f"{post.slug}: '{filename}' does not match its media manifest entry"
                            )
                        source_file = media_dir / filename
                    elif subitem.kind == "gallery":
                        source_file = legacy_images_dir / filename
                    else:
                        raise SourceError(
                            f"{post.slug}: media filenames must use the format 00001.ext"
                        )

                    if not source_file.is_file():
                        raise FileNotFoundError(
                            f"{source_file} referenced by post '{post.slug}'"
                        )
                    references[filename] = source_file

        published_names = {
            filename
            for post in posts_to_render
            for subitem in post.subitems
            for filename in (
                [image.filename for image in subitem.media]
                if subitem.kind == "gallery"
                else [media.filename for media in subitem.audio]
                if subitem.kind == "audio" and subitem.audio
                else [subitem.filename]
                if subitem.kind in {"audio", "document"}
                else []
            )
        }
        with tempfile.TemporaryDirectory(prefix="folio-web-images-") as image_temp:
            image_temp_dir = Path(image_temp)
            for filename in sorted(published_names):
                source_file = references[filename]
                if Path(filename).suffix.lower() in IMAGE_EXTENSIONS:
                    _, prepared_file = _prepare_image_output(source_file, image_temp_dir)
                    if prepared_file.stat().st_size > MAX_PROCESSED_IMAGE_BYTES:
                        raise SourceError(
                            f"{filename}: image exceeds the "
                            f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
                        )
                else:
                    prepared_file = source_file
                destination = temporary_dir / "vv" / filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(prepared_file, destination)

        enriched_posts = []
        for post in posts_to_render:
            enriched_subitems = []
            for subitem in post.subitems:
                if (
                    subitem.kind == "document"
                    and Path(subitem.filename).suffix.lower() in RENDERED_DOCUMENT_EXTENSIONS
                ):
                    text = references[subitem.filename].read_text(encoding="utf-8")
                    enriched_subitems.append(replace(subitem, text_html=render_markdown(text)))
                elif (
                    subitem.kind == "document"
                    and Path(subitem.filename).suffix.lower() in HTML_DOCUMENT_EXTENSIONS
                ):
                    source_html = references[subitem.filename].read_text(encoding="utf-8")
                    enriched_subitems.append(
                        replace(subitem, text_html=sanitize_document_html(source_html))
                    )
                else:
                    enriched_subitems.append(subitem)
            enriched_posts.append(replace(post, subitems=tuple(enriched_subitems)))

        environment = Environment(
            loader=FileSystemLoader(templates_dir),
            autoescape=select_autoescape(("html", "xml")),
        )
        environment.filters["rss_date"] = _rss_date
        show_submit_link = config["site"].get("show_submit_link", False)
        if not isinstance(show_submit_link, bool):
            raise SourceError("config.toml: site.show_submit_link must be a boolean")
        rss_enabled = config["site"].get("rss_enabled", False)
        if not isinstance(rss_enabled, bool):
            raise SourceError("config.toml: site.rss_enabled must be a boolean")
        has_logo = render_logo_assets(project_root, temporary_dir)
        template = environment.get_template("index.html.jinja")
        initial_posts = enriched_posts[:INITIAL_POST_COUNT]
        older_posts = enriched_posts[INITIAL_POST_COUNT:]
        archive_chunks = [
            older_posts[index : index + ARCHIVE_BATCH_SIZE]
            for index in range(0, len(older_posts), ARCHIVE_BATCH_SIZE)
        ]
        archive_names = [f"older-{index + 1:03d}.html" for index in range(len(archive_chunks))]
        rendered = template.render(
            site=config["site"],
            social_links=social_links,
            has_logo=has_logo,
            show_submit_link=show_submit_link,
            rss_enabled=rss_enabled,
            posts=initial_posts,
            empty_message=empty_message if empty_site else None,
            archive_mode=False,
            next_page=archive_names[0] if archive_names else None,
        )
        (temporary_dir / "index.html").write_text(rendered, encoding="utf-8")
        submit_page = environment.get_template("submit.html.jinja").render(
            site=config["site"], has_logo=has_logo, social_links=social_links,
            rss_enabled=rss_enabled,
        )
        (temporary_dir / "submit.html").write_text(submit_page, encoding="utf-8")

        if rss_enabled:
            feed = environment.get_template("rss.xml.jinja").render(
                site=config["site"],
                posts=published_posts,
            )
            (temporary_dir / "z.xml").write_text(feed, encoding="utf-8")

        for index, chunk in enumerate(archive_chunks):
            archive = template.render(
                site=config["site"],
                social_links=social_links,
                has_logo=has_logo,
                show_submit_link=show_submit_link,
                rss_enabled=rss_enabled,
                posts=chunk,
                empty_message=None,
                archive_mode=True,
                next_page=(
                    archive_names[index + 1]
                    if index + 1 < len(archive_names)
                    else None
                ),
            )
            (temporary_dir / archive_names[index]).write_text(archive, encoding="utf-8")

        if static_dir.exists():
            for source in static_dir.iterdir():
                if source.is_file():
                    shutil.copy2(source, temporary_dir / source.name)

        for path in temporary_dir.rglob("*"):
            if path.is_file() and path.stat().st_size > MAX_DEPLOYED_FILE_BYTES:
                raise SourceError(
                    f"{path.relative_to(temporary_dir)} is {path.stat().st_size} bytes; "
                    f"deployed files must not exceed {MAX_DEPLOYED_FILE_BYTES} bytes"
                )
        max_files = build_config.get("max_files", 20_000)
        if not isinstance(max_files, int) or isinstance(max_files, bool) or max_files < 1:
            raise SourceError("config.toml: build.max_files must be a positive integer")
        generated_files = sum(path.is_file() for path in temporary_dir.rglob("*"))
        if generated_files > max_files:
            raise SourceError(
                f"build output has {generated_files} files; limit is {max_files}"
            )

        backup_dir = output_dir.with_name(output_dir.name + ".old")
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        if output_dir.exists():
            output_dir.rename(backup_dir)
            try:
                temporary_dir.rename(output_dir)
            except Exception:
                backup_dir.rename(output_dir)
                raise
            shutil.rmtree(backup_dir, ignore_errors=True)
        else:
            temporary_dir.rename(output_dir)
    except Exception:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise

    return len(published_posts), drafts
