import hashlib
import json
import os
import shutil
import tempfile
import threading
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import replace
from email.utils import format_datetime
from importlib.metadata import version as package_version
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageOps, __version__ as pillow_version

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
    (Path("templates/contact.html.jinja"), "template"),
    (Path("templates/guestbook.html.jinja"), "template"),
    (Path("templates/_site_header.html.jinja"), "template"),
    (Path("templates/_post.html.jinja"), "template"),
    (Path("templates/rss.xml.jinja"), "template"),
    (Path("templates/_social_links.html.jinja"), "template"),
    (Path("static/z.css"), "static"),
    (Path("static/z.js"), "static"),
    (Path("static/submit.js"), "static"),
    (Path("static/contact.js"), "static"),
    (Path("static/guestbook.js"), "static"),
    (Path("static/_routes.json"), "static"),
    (Path("functions/api/submit.js"), "function"),
    (Path("functions/api/contact.js"), "function"),
    (Path("functions/api/guestbook.js"), "function"),
)

INITIAL_POST_COUNT = 5
ARCHIVE_BATCH_SIZE = 10
WEB_IMAGE_RECOMPRESS_BYTES = 2 * 1024 * 1024
BUILD_CACHE_VERSION = 2


def _build_cache_path(project_root: Path, output_dir: Path) -> Path:
    cache_home = os.environ.get("XDG_CACHE_HOME")
    cache_root = (
        Path(cache_home).expanduser()
        if cache_home
        else Path.home() / ".cache"
    )
    key = hashlib.sha256(
        f"{project_root.resolve()}\0{output_dir.resolve()}".encode("utf-8")
    ).hexdigest()
    return cache_root / "folio" / "build" / f"{key}.json"


def _file_signature(path: Path) -> list[int]:
    info = path.stat()
    return [
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    ]


def _parse_stable_post(
    source: Path,
    *,
    render_text: bool,
    expected_signature: list[int] | None = None,
):
    before = _file_signature(source)
    if expected_signature is not None and before != expected_signature:
        raise SourceError(f"{source}: post changed during the build; retry the build")
    post = parse_post(source, render_text=render_text)
    after = _file_signature(source)
    if before != after or (expected_signature is not None and after != expected_signature):
        raise SourceError(f"{source}: post changed during the build; retry the build")
    return post, after


def _load_build_cache(
    path: Path,
) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, object]]]:
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}, {}
    if not isinstance(cache, dict) or cache.get("version") != BUILD_CACHE_VERSION:
        return {}, {}

    def valid_entries(name: str) -> dict[str, dict[str, object]]:
        value = cache.get(name)
        if not isinstance(value, dict):
            return {}
        return {
            key: entry
            for key, entry in value.items()
            if isinstance(key, str) and isinstance(entry, dict)
        }

    return valid_entries("assets"), valid_entries("outputs")


def _write_build_cache(
    path: Path,
    assets: dict[str, dict[str, object]],
    outputs: dict[str, dict[str, object]],
) -> None:
    temporary_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(
                {
                    "version": BUILD_CACHE_VERSION,
                    "assets": assets,
                    "outputs": outputs,
                },
                handle,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except OSError:
        # A cache miss only costs time. It must never make a valid site build
        # fail when the user's XDG cache is unavailable or read-only.
        pass
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _input_fingerprint(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _directory_signature(directory: Path) -> list[list[object]]:
    if not directory.is_dir():
        return []
    return [
        [path.relative_to(directory).as_posix(), _file_signature(path)]
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    ]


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
    build_cache_path = _build_cache_path(project_root, output_dir)
    previous_media_cache, previous_output_cache = _load_build_cache(build_cache_path)
    next_media_cache: dict[str, dict[str, object]] = {}
    next_output_cache: dict[str, dict[str, object]] = {}

    logo_source = project_root / "site-assets/logo.png"
    renderer_sources = (
        Path(__file__),
        Path(__file__).with_name("parser.py"),
        Path(__file__).with_name("frontmatter.py"),
        Path(__file__).with_name("site_branding.py"),
        Path(__file__).with_name("site_links.py"),
    )
    render_environment_key = _input_fingerprint(
        {
            "cache_version": BUILD_CACHE_VERSION,
            "config": _file_signature(project_root / "config.toml"),
            "templates": _directory_signature(templates_dir),
            "renderer": [_file_signature(path) for path in renderer_sources],
            "markdown_version": package_version("Markdown"),
            "jinja_version": package_version("Jinja2"),
            "logo": _file_signature(logo_source) if logo_source.is_file() else None,
            "include_drafts": include_drafts,
            "empty_site": empty_site,
            "empty_message": empty_message,
        }
    )
    media_processor_key = _input_fingerprint(
        [
            BUILD_CACHE_VERSION,
            _file_signature(Path(__file__)),
            _file_signature(Path(__file__).with_name("image_import.py")),
            pillow_version,
        ]
    )

    all_posts = []
    post_sources: dict[str, Path] = {}
    post_source_signatures: dict[str, list[int]] = {}
    if not empty_site:
        for source in sorted(posts_dir.glob("*.txt")):
            post, post_signature = _parse_stable_post(
                source,
                render_text=False,
            )
            all_posts.append(post)
            post_sources[post.slug] = source
            post_source_signatures[post.slug] = post_signature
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

    def reuse_output(relative_name: str, input_key: str) -> bool:
        cached = previous_output_cache.get(relative_name, {})
        if cached.get("key") != input_key:
            return False
        previous_output = output_dir / relative_name
        if not previous_output.is_file():
            return False
        try:
            if cached.get("output") != _file_signature(previous_output):
                return False
        except OSError:
            return False

        destination = temporary_dir / relative_name
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(previous_output, destination)
        except OSError:
            shutil.copy2(previous_output, destination)
        next_output_cache[relative_name] = {"key": input_key}
        return True

    def record_output(relative_name: str, input_key: str) -> None:
        next_output_cache[relative_name] = {"key": input_key}

    try:
        references: dict[str, Path] = {}
        post_asset_names: dict[str, set[str]] = {}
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
                    post_asset_names.setdefault(post.slug, set()).add(filename)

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
        source_signatures = {
            filename: _file_signature(references[filename])
            for filename in published_names
        }
        post_input_keys: dict[str, str] = {}
        for post in posts_to_render:
            source = post_sources[post.slug]
            post_dependencies = [
                [filename, source_signatures[filename]]
                for filename in sorted(post_asset_names.get(post.slug, set()))
                if filename in source_signatures
            ]
            post_input_keys[post.slug] = _input_fingerprint(
                [
                    source.relative_to(project_root).as_posix(),
                    post_source_signatures[post.slug],
                    post_dependencies,
                ]
            )
        with tempfile.TemporaryDirectory(prefix="folio-web-images-") as image_temp:
            image_temp_dir = Path(image_temp)
            for filename in sorted(published_names):
                source_file = references[filename]
                destination = temporary_dir / "vv" / filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                source_signature = source_signatures[filename]
                previous_output = output_dir / "vv" / filename
                cached = previous_media_cache.get(filename, {})
                reusable = (
                    cached.get("version") == BUILD_CACHE_VERSION
                    and cached.get("source") == source_signature
                    and cached.get("processor") == media_processor_key
                    and previous_output.is_file()
                )
                if reusable:
                    try:
                        reusable = cached.get("output") == _file_signature(previous_output)
                    except OSError:
                        reusable = False

                if reusable:
                    try:
                        os.link(previous_output, destination)
                    except OSError:
                        shutil.copy2(previous_output, destination)
                else:
                    if Path(filename).suffix.lower() in IMAGE_EXTENSIONS:
                        _, prepared_file = _prepare_image_output(source_file, image_temp_dir)
                        if prepared_file.stat().st_size > MAX_PROCESSED_IMAGE_BYTES:
                            raise SourceError(
                                f"{filename}: image exceeds the "
                                f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
                            )
                    else:
                        prepared_file = source_file
                    shutil.copy2(prepared_file, destination)
                next_media_cache[filename] = {
                    "version": BUILD_CACHE_VERSION,
                    "source": source_signature,
                    "processor": media_processor_key,
                }

        def enrich_posts(posts: list) -> list:
            enriched = []
            for lightweight_post in posts:
                post, _source_signature = _parse_stable_post(
                    post_sources[lightweight_post.slug],
                    render_text=True,
                    expected_signature=post_source_signatures[lightweight_post.slug],
                )
                enriched_subitems = []
                for subitem in post.subitems:
                    if (
                        subitem.kind == "document"
                        and Path(subitem.filename).suffix.lower() in RENDERED_DOCUMENT_EXTENSIONS
                    ):
                        text = references[subitem.filename].read_text(encoding="utf-8")
                        enriched_subitems.append(
                            replace(subitem, text_html=render_markdown(text))
                        )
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
                enriched.append(replace(post, subitems=tuple(enriched_subitems)))
            return enriched

        environment = Environment(
            loader=FileSystemLoader(templates_dir),
            autoescape=select_autoescape(("html", "xml")),
        )
        environment.filters["rss_date"] = _rss_date
        show_submit_link = config["site"].get("show_submit_link", False)
        if not isinstance(show_submit_link, bool):
            raise SourceError("config.toml: site.show_submit_link must be a boolean")
        show_guestbook_link = config["site"].get("show_guestbook_link", False)
        if not isinstance(show_guestbook_link, bool):
            raise SourceError("config.toml: site.show_guestbook_link must be a boolean")
        show_contact_link = config["site"].get("show_contact_link", False)
        if not isinstance(show_contact_link, bool):
            raise SourceError("config.toml: site.show_contact_link must be a boolean")
        rss_enabled = config["site"].get("rss_enabled", False)
        if not isinstance(rss_enabled, bool):
            raise SourceError("config.toml: site.rss_enabled must be a boolean")
        has_logo = render_logo_assets(project_root, temporary_dir)
        template = environment.get_template("index.html.jinja")
        initial_posts = posts_to_render[:INITIAL_POST_COUNT]
        older_posts = posts_to_render[INITIAL_POST_COUNT:]
        archive_chunks = [
            older_posts[index : index + ARCHIVE_BATCH_SIZE]
            for index in range(0, len(older_posts), ARCHIVE_BATCH_SIZE)
        ]
        archive_names = [f"older-{index + 1:03d}.html" for index in range(len(archive_chunks))]
        index_key = _input_fingerprint(
            [
                render_environment_key,
                "index",
                archive_names[0] if archive_names else None,
                [post_input_keys[post.slug] for post in initial_posts],
                empty_message if empty_site else None,
            ]
        )
        if not reuse_output("index.html", index_key):
            rendered = template.render(
                site=config["site"],
                social_links=social_links,
                has_logo=has_logo,
                show_submit_link=show_submit_link,
                show_guestbook_link=show_guestbook_link,
                show_contact_link=show_contact_link,
                rss_enabled=rss_enabled,
                current_page="index",
                posts=enrich_posts(initial_posts),
                empty_message=empty_message if empty_site else None,
                archive_mode=False,
                next_page=archive_names[0] if archive_names else None,
            )
            (temporary_dir / "index.html").write_text(rendered, encoding="utf-8")
            record_output("index.html", index_key)

        submit_key = _input_fingerprint([render_environment_key, "submit"])
        if not reuse_output("submit.html", submit_key):
            submit_page = environment.get_template("submit.html.jinja").render(
                site=config["site"], has_logo=has_logo, social_links=social_links,
                rss_enabled=rss_enabled, show_guestbook_link=show_guestbook_link,
                show_submit_link=show_submit_link, show_contact_link=show_contact_link,
                current_page="submit",
            )
            (temporary_dir / "submit.html").write_text(submit_page, encoding="utf-8")
            record_output("submit.html", submit_key)

        contact_key = _input_fingerprint([render_environment_key, "contact"])
        if not reuse_output("contact.html", contact_key):
            contact_page = environment.get_template("contact.html.jinja").render(
                site=config["site"], has_logo=has_logo, social_links=social_links,
                rss_enabled=rss_enabled, show_guestbook_link=show_guestbook_link,
                show_submit_link=show_submit_link, show_contact_link=show_contact_link,
                current_page="contact",
            )
            (temporary_dir / "contact.html").write_text(contact_page, encoding="utf-8")
            record_output("contact.html", contact_key)

        guestbook_key = _input_fingerprint([render_environment_key, "guestbook"])
        if not reuse_output("guestbook.html", guestbook_key):
            guestbook_page = environment.get_template("guestbook.html.jinja").render(
                site=config["site"], has_logo=has_logo, social_links=social_links,
                show_submit_link=show_submit_link,
                show_contact_link=show_contact_link,
                show_guestbook_link=show_guestbook_link, rss_enabled=rss_enabled,
                current_page="guestbook",
            )
            (temporary_dir / "guestbook.html").write_text(guestbook_page, encoding="utf-8")
            record_output("guestbook.html", guestbook_key)

        if rss_enabled:
            rss_key = _input_fingerprint(
                [
                    render_environment_key,
                    "rss",
                    [post_input_keys[post.slug] for post in published_posts],
                ]
            )
            if not reuse_output("z.xml", rss_key):
                feed = environment.get_template("rss.xml.jinja").render(
                    site=config["site"],
                    posts=published_posts,
                )
                (temporary_dir / "z.xml").write_text(feed, encoding="utf-8")
                record_output("z.xml", rss_key)

        for index, chunk in enumerate(archive_chunks):
            next_page = (
                archive_names[index + 1]
                if index + 1 < len(archive_names)
                else None
            )
            archive_key = _input_fingerprint(
                [
                    render_environment_key,
                    "archive",
                    next_page,
                    [post_input_keys[post.slug] for post in chunk],
                ]
            )
            if reuse_output(archive_names[index], archive_key):
                continue
            archive = template.render(
                site=config["site"],
                social_links=social_links,
                has_logo=has_logo,
                show_submit_link=show_submit_link,
                show_guestbook_link=show_guestbook_link,
                show_contact_link=show_contact_link,
                rss_enabled=rss_enabled,
                current_page="index",
                posts=enrich_posts(chunk),
                empty_message=None,
                archive_mode=True,
                next_page=next_page,
            )
            (temporary_dir / archive_names[index]).write_text(archive, encoding="utf-8")
            record_output(archive_names[index], archive_key)

        if static_dir.exists():
            for source in static_dir.iterdir():
                if source.is_file():
                    destination = temporary_dir / source.name
                    if destination.exists():
                        raise SourceError(
                            f"static/{source.name} collides with a generated output file"
                        )
                    shutil.copy2(source, destination)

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

        for filename, entry in next_media_cache.items():
            try:
                entry["output"] = _file_signature(output_dir / "vv" / filename)
            except OSError:
                continue
        for filename, entry in next_output_cache.items():
            try:
                entry["output"] = _file_signature(output_dir / filename)
            except OSError:
                continue
        _write_build_cache(build_cache_path, next_media_cache, next_output_cache)
    except Exception:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise

    return len(published_posts), drafts
