"""Clear generated site content with optional source-data retention."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .builder import build, build_transaction
from .config import load_config, output_directory
from .frontmatter import SourceError
from .project_lock import project_mutation_lock


def clear_site(
    project_root: Path,
    *,
    keep_data: bool = True,
    message: str | None = None,
) -> dict[str, Any]:
    """Build an empty published index, preserving source content by default."""
    with project_mutation_lock(project_root):
        with build_transaction():
            return _clear_site(
                project_root,
                keep_data=keep_data,
                message=message,
            )


def _clear_site(
    project_root: Path,
    *,
    keep_data: bool,
    message: str | None,
) -> dict[str, Any]:
    root = project_root.resolve()
    config = load_config(root)
    output_dir = output_directory(root, config)
    if keep_data:
        published, drafts = build(
            root,
            empty_site=True,
            empty_message=message,
        )
        return {
            "published": published,
            "drafts": drafts,
            "output": str(output_dir),
            "kept_data": True,
        }

    paths = config["paths"]
    configured_directories = [
        root / paths["posts"],
        root / paths["media"],
        root / paths.get("images", "content/media/images"),
        root / ".author-history",
    ]
    for directory in configured_directories:
        if directory.is_symlink():
            raise SourceError(f"{directory}: refusing to clear a symbolic-link directory")
    posts_dir, media_dir, legacy_images_dir, history_dir = (
        directory.resolve() for directory in configured_directories
    )
    manifest_configured = root / paths["media_manifest"]
    manifest_path = manifest_configured.resolve()
    if manifest_configured.is_symlink():
        raise SourceError(f"{manifest_configured}: refusing to replace a symbolic-link manifest")
    preview_dir = root / ".author-preview"
    if preview_dir.is_symlink():
        raise SourceError(f"{preview_dir}: refusing to remove a symbolic-link preview")

    source_directories = [posts_dir, media_dir, legacy_images_dir, history_dir]
    if any(path == root for path in source_directories):
        raise SourceError("refusing to clear a source directory that is the project root")
    for directory in source_directories:
        if directory.exists() and not directory.is_dir():
            raise SourceError(f"{directory}: configured content path is not a directory")
    for index, path in enumerate(source_directories):
        if any(path in other.parents or other in path.parents for other in source_directories[index + 1:]):
            raise SourceError("configured content directories must not overlap")
    if any(
        output_dir == source or output_dir in source.parents or source in output_dir.parents
        for source in source_directories
    ):
        raise SourceError("configured build output overlaps a content directory")
    if any(
        manifest_path == source
        or manifest_path in source.parents
        or source in manifest_path.parents
        for source in source_directories
    ):
        raise SourceError("configured media manifest overlaps a content directory")

    manifest: dict[str, Any] = {"assets": [], "last_allocated_id": 0}
    if manifest_configured.is_symlink() or manifest_path.exists():
        if manifest_configured.is_symlink() or not manifest_path.is_file():
            raise SourceError(f"{manifest_path}: refusing to replace an invalid manifest")
        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise SourceError(f"{manifest_path}: unable to read media manifest: {exc}") from exc
        if not isinstance(raw_manifest, dict):
            raise SourceError(f"{manifest_path}: media manifest must be an object")
        last_id = raw_manifest.get("last_allocated_id", 0)
        if not isinstance(last_id, int) or isinstance(last_id, bool) or last_id < 0:
            raise SourceError(f"{manifest_path}: invalid last_allocated_id")
        manifest["last_allocated_id"] = last_id
        for key, value in raw_manifest.items():
            if key not in {"assets", "last_allocated_id"}:
                manifest[key] = value

    entries: list[Path] = []
    for source in sorted(posts_dir.glob("*.txt")) if posts_dir.is_dir() else []:
        entries.append(source)
    for directory in (media_dir, legacy_images_dir):
        if directory.is_symlink():
            raise SourceError(f"{directory}: refusing to clear a symbolic-link directory")
        if directory.is_dir():
            entries.extend(sorted(directory.iterdir()))
    if history_dir.is_symlink():
        raise SourceError(f"{history_dir}: refusing to clear a symbolic-link history")
    if history_dir.exists():
        entries.append(history_dir)

    stage_dirs: dict[Path, Path] = {}
    moved: list[tuple[Path, Path]] = []
    manifest_staged: Path | None = None
    manifest_write_started = False
    created_directories: list[Path] = []

    def ensure_directory(directory: Path) -> None:
        missing = []
        parent = directory
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for item in reversed(missing):
            item.mkdir()
            created_directories.append(item)

    def stage_for(parent: Path) -> Path:
        parent = parent.resolve()
        if parent not in stage_dirs:
            ensure_directory(parent)
            stage_dirs[parent] = Path(tempfile.mkdtemp(
                prefix=".folio-clear-staging-",
                dir=parent,
            ))
        return stage_dirs[parent]

    try:
        for index, source in enumerate(entries):
            if source.is_symlink():
                raise SourceError(f"{source}: refusing to stage a symbolic link")
            destination = stage_for(source.parent) / f"content-{index:06d}"
            source.rename(destination)
            moved.append((destination, source))

        ensure_directory(manifest_path.parent)
        if manifest_path.exists():
            staged_manifest = stage_for(manifest_path.parent) / "manifest.json.original"
            manifest_path.rename(staged_manifest)
            manifest_staged = staged_manifest
        manifest_write_started = True
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        for directory in (posts_dir, media_dir):
            ensure_directory(directory)
        build(root, empty_site=True, empty_message=message)
    except Exception as exc:
        rollback_errors: list[tuple[str, OSError]] = []
        if manifest_write_started:
            try:
                manifest_path.unlink(missing_ok=True)
            except OSError as rollback_exc:
                rollback_errors.append((str(manifest_path), rollback_exc))
        if manifest_staged is not None and manifest_staged.exists():
            try:
                ensure_directory(manifest_path.parent)
                manifest_staged.rename(manifest_path)
            except OSError as rollback_exc:
                rollback_errors.append((str(manifest_staged), rollback_exc))
        for staged, original in reversed(moved):
            try:
                ensure_directory(original.parent)
                if staged.exists():
                    staged.rename(original)
            except OSError as rollback_exc:
                rollback_errors.append((str(staged), rollback_exc))
        recovery_directories: list[Path] = []
        for stage_dir in stage_dirs.values():
            if not stage_dir.exists():
                continue
            try:
                if any(stage_dir.iterdir()):
                    recovery_directories.append(stage_dir)
                else:
                    stage_dir.rmdir()
            except OSError as rollback_exc:
                recovery_directories.append(stage_dir)
                rollback_errors.append((str(stage_dir), rollback_exc))
        for directory in reversed(created_directories):
            try:
                directory.rmdir()
            except OSError:
                pass
        if recovery_directories or rollback_errors:
            locations = ", ".join(str(path) for path in recovery_directories)
            failures = "; ".join(
                f"{path}: {error}" for path, error in rollback_errors
            )
            detail = (
                "Staged recovery data may remain at " + locations
                if locations
                else ""
            )
            if failures:
                detail += (". " if detail else "") + f"Restoration also failed: {failures}"
            raise SourceError(f"Clear site failed: {exc}. {detail}") from exc
        raise

    for stage_dir in stage_dirs.values():
        shutil.rmtree(stage_dir)
    index_path = output_dir / "index.html"
    if index_path.is_file():
        index_path.touch()
    preview_dir = preview_dir.resolve()
    if preview_dir.is_dir():
        shutil.rmtree(preview_dir)
    return {
        "published": 0,
        "drafts": 0,
        "output": str(output_dir),
        "kept_data": False,
    }
