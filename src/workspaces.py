import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from .config import load_config
from .frontmatter import SourceError


WORKSPACE_STATE_VERSION = 1
MAX_RECENT_PROJECTS = 10
APPLICATION_ROOT = Path(__file__).resolve().parents[1]


def workspace_state_path() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME")
    if config_home:
        return Path(config_home).expanduser() / "author" / "state.json"
    return Path.home() / ".config" / "author" / "state.json"


def load_workspace_state(path: Path | None = None) -> dict[str, object]:
    state_path = path or workspace_state_path()
    if not state_path.exists():
        return {"version": WORKSPACE_STATE_VERSION, "last_project": None, "recent_projects": []}

    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SourceError(f"{state_path}: unable to read Folio settings: {exc}") from exc

    if (
        not isinstance(value, dict)
        or type(value.get("version")) is not int
        or value.get("version") != WORKSPACE_STATE_VERSION
    ):
        raise SourceError(f"{state_path}: unsupported or invalid Folio settings format")

    last_project = value.get("last_project")
    recent_projects = value.get("recent_projects")
    if last_project is not None and not _is_absolute_path(last_project):
        raise SourceError(f"{state_path}: last_project must be an absolute path")
    if not isinstance(recent_projects, list) or not all(
        _is_absolute_path(project) for project in recent_projects
    ):
        raise SourceError(f"{state_path}: recent_projects must be absolute paths")

    return {
        "version": WORKSPACE_STATE_VERSION,
        "last_project": last_project,
        "recent_projects": recent_projects[:MAX_RECENT_PROJECTS],
    }


def remember_workspace(project_root: Path, path: Path | None = None) -> None:
    state_path = path or workspace_state_path()
    state = load_workspace_state(state_path)
    project = str(project_root.resolve())
    recent = [project, *(item for item in state["recent_projects"] if item != project)]
    updated = {
        "version": WORKSPACE_STATE_VERSION,
        "last_project": project,
        "recent_projects": recent[:MAX_RECENT_PROJECTS],
    }

    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=state_path.parent,
            prefix=f".{state_path.name}.",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(updated, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, state_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def validate_author_project(project_root: Path) -> Path:
    root = project_root.expanduser().resolve()
    if not root.is_dir():
        raise SourceError(f"{root}: project directory does not exist")

    try:
        config = load_config(root)
    except (OSError, ValueError) as exc:
        raise SourceError(f"{root / 'config.toml'}: unable to load project: {exc}") from exc

    paths = config.get("paths")
    if not isinstance(paths, dict):
        raise SourceError(f"{root / 'config.toml'}: project requires a [paths] table")
    required_path_keys = ("posts", "media", "media_manifest", "templates", "static")
    missing_keys = [key for key in required_path_keys if not isinstance(paths.get(key), str)]
    if missing_keys:
        raise SourceError(
            f"{root / 'config.toml'}: missing path settings: {', '.join(missing_keys)}"
        )

    required_directories = (
        root / paths["posts"],
        root / paths["media"],
        root / paths["templates"],
        root / paths["static"],
        root / "authoring_static",
    )
    required_files = (
        root / paths["media_manifest"],
        root / "templates" / "author.html.jinja",
        root / paths["templates"] / "index.html.jinja",
    )
    missing_directories = [path for path in required_directories if not path.is_dir()]
    missing_files = [path for path in required_files if not path.is_file()]
    missing = [*missing_directories, *missing_files]
    if missing:
        relatives = ", ".join(_relative_or_absolute(path, root) for path in missing)
        raise SourceError(f"{root}: not a Folio project; missing {relatives}")
    return root


def initialize_author_project(
    project_root: Path,
    *,
    application_root: Path = APPLICATION_ROOT,
) -> Path:
    target = project_root.expanduser()
    if target.is_symlink():
        raise SourceError(f"{target}: refusing to initialize a symbolic-link directory")
    target = target.resolve()
    source = application_root.resolve()
    if target == source or target in source.parents or source in target.parents:
        raise SourceError(
            f"{target}: choose a site directory separate from the Folio program directory"
        )
    if target.exists() and not target.is_dir():
        raise SourceError(f"{target}: site project path is not a directory")
    if target.is_dir() and any(target.iterdir()):
        raise SourceError(
            f"{target}: refusing to initialize a non-empty directory; "
            "choose an empty directory or an existing Folio project"
        )

    required_assets = ("templates", "static", "authoring_static")
    missing_assets = [
        name for name in required_assets if not (source / name).is_dir()
    ]
    if missing_assets:
        raise SourceError(
            f"{source}: cannot initialize a site; missing "
            + ", ".join(missing_assets)
            + " from the Folio program"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}.author-", dir=target.parent))
    try:
        for name in required_assets:
            shutil.copytree(source / name, stage / name)
        (stage / "content/posts").mkdir(parents=True)
        (stage / "content/media/vv").mkdir(parents=True)
        (stage / "content/media/manifest.json").write_text(
            '{"assets": [], "last_allocated_id": 0}\n',
            encoding="utf-8",
        )
        (stage / "config.toml").write_text(
            """[site]
title = "My Journal"
language = "en"
timezone = "UTC"

[paths]
posts = "content/posts"
media = "content/media/vv"
media_manifest = "content/media/manifest.json"
images = "content/media/images"
audio = "content/media/audio"
templates = "templates"
static = "static"
output = "build"

[build]
clean_output = true
max_files = 20000
sync_program_assets = true
""",
            encoding="utf-8",
        )
        validate_author_project(stage)

        target_existed = target.exists()
        if target_existed:
            target.rmdir()
        try:
            stage.rename(target)
        except OSError:
            if target_existed:
                target.mkdir()
            raise
    except (OSError, SourceError) as exc:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        if isinstance(exc, SourceError):
            raise
        raise SourceError(f"{target}: unable to initialize site project: {exc}") from exc
    return target


def _is_absolute_path(value: object) -> bool:
    return isinstance(value, str) and Path(value).is_absolute()


def _relative_or_absolute(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def select_author_project(
    *,
    project_dir: Path | None = None,
    setup: bool = False,
    state_file: Path | None = None,
    cwd: Path | None = None,
    interactive: bool = False,
    initialize_if_empty: bool = False,
    input_fn: Callable[[str], str] = input,
) -> Path:
    if setup and project_dir is not None:
        raise SourceError("--setup and --project-dir cannot be used together")
    if setup and not interactive:
        raise SourceError("`folio --setup` requires an interactive terminal")

    state = load_workspace_state(state_file)
    if project_dir is not None:
        selected = _validate_or_initialize(
            project_dir,
            initialize_if_empty=initialize_if_empty,
        )
    elif setup:
        selected = _validate_or_initialize(
            _prompt_for_project(state, input_fn=input_fn, cwd=cwd or Path.cwd()),
            initialize_if_empty=initialize_if_empty,
        )
    else:
        current = cwd or Path.cwd()
        candidates = []
        if current.resolve() != APPLICATION_ROOT:
            candidates.append(current)
        last_project = state["last_project"]
        if (
            isinstance(last_project, str)
            and Path(last_project).resolve() != APPLICATION_ROOT
        ):
            candidates.append(Path(last_project))
        selected = None
        for candidate in candidates:
            try:
                selected = validate_author_project(candidate)
                break
            except SourceError:
                continue
        if selected is None:
            if not interactive:
                raise SourceError(
                    "No current or remembered site project is available. "
                    "Run `folio --setup` or pass `--project-dir`."
                )
            selected = _validate_or_initialize(
                _prompt_for_project(state, input_fn=input_fn, cwd=current),
                initialize_if_empty=initialize_if_empty,
            )

    remember_workspace(selected, state_file)
    return selected


def _validate_or_initialize(
    project_root: Path,
    *,
    initialize_if_empty: bool,
) -> Path:
    try:
        return validate_author_project(project_root)
    except SourceError:
        if not initialize_if_empty:
            raise
        return initialize_author_project(project_root)


def _prompt_for_project(
    state: dict[str, object],
    *,
    input_fn: Callable[[str], str],
    cwd: Path,
) -> Path:
    recent_projects = state["recent_projects"]
    assert isinstance(recent_projects, list)
    if recent_projects:
        print("Recent Folio projects:")
        for index, project in enumerate(recent_projects, start=1):
            print(f"  {index}. {project}")
        print("Enter a number to reopen one, or type another project path.")

    answer = input_fn("Project path (blank to cancel): ").strip()
    if not answer:
        raise SourceError("Project selection cancelled.")
    if answer.isdecimal() and 1 <= int(answer) <= len(recent_projects):
        return Path(recent_projects[int(answer) - 1])
    path = Path(answer).expanduser()
    return path if path.is_absolute() else cwd / path
