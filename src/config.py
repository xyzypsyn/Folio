from pathlib import Path
from typing import Any

import tomllib

from .frontmatter import SourceError


def load_config(project_root: Path) -> dict[str, Any]:
    with (project_root / "config.toml").open("rb") as handle:
        return tomllib.load(handle)


def output_directory(project_root: Path, config: dict[str, Any]) -> Path:
    root = project_root.resolve()
    paths = config.get("paths")
    if not isinstance(paths, dict):
        raise SourceError("config.toml: project requires a [paths] table")
    value = paths.get("output", "build")
    if not isinstance(value, str) or not value.strip():
        raise SourceError("config.toml: paths.output must be a non-empty directory path")

    configured = Path(value).expanduser()
    destination = (configured if configured.is_absolute() else root / configured).resolve()
    if destination == root or destination in root.parents:
        raise SourceError(
            "config.toml: paths.output must not be the project directory or one of its parents"
        )
    preview = (root / ".author-preview").resolve()
    if (
        destination == preview
        or destination in preview.parents
        or preview in destination.parents
    ):
        raise SourceError(
            "config.toml: paths.output must not overlap the local Folio preview"
        )

    source_keys = (
        "posts",
        "media",
        "media_manifest",
        "images",
        "audio",
        "templates",
        "static",
    )
    for key in source_keys:
        source_value = paths.get(key)
        if not isinstance(source_value, str):
            continue
        source = Path(source_value).expanduser()
        source = (source if source.is_absolute() else root / source).resolve()
        if (
            destination == source
            or destination in source.parents
            or source in destination.parents
        ):
            raise SourceError(
                f"config.toml: paths.output must not overlap paths.{key}"
            )
    return destination
