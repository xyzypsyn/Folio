import copy
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import ParseError
from tomlkit.items import Table

from .config import load_config, output_directory
from .deployment import create_pages_project, validate_pages_target
from .frontmatter import SourceError
from .project_lock import project_mutation_lock, serialize_project_mutation
from .site_branding import LOGO_SOURCE
from .site_links import SOCIAL_PLATFORMS, site_social_links, social_setting_value
from .submissions import DATABASE_NAME, submission_database


def _read_config_document(config_path: Path):
    try:
        return tomlkit.parse(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ParseError) as exc:
        raise SourceError(f"{config_path}: unable to read project settings: {exc}") from exc


def _write_config_document(root: Path, config_path: Path, document) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=root,
            prefix=".config.toml.",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(tomlkit.dumps(document))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, stat.S_IMODE(config_path.stat().st_mode))
        os.replace(temporary_path, config_path)
    except OSError as exc:
        raise SourceError(f"{config_path}: unable to save project settings: {exc}") from exc
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def project_settings(project_root: Path) -> dict[str, Any]:
    config = load_config(project_root)
    site = config.get("site", {})
    paths = config.get("paths", {})
    deploy = config.get("deploy", {})
    authoring = config.get("authoring", {})
    if not isinstance(site, dict):
        raise SourceError("config.toml: project requires a [site] table")
    site_title = site.get("title", "Journal")
    if (
        not isinstance(site_title, str)
        or not site_title.strip()
        or len(site_title.strip()) > 120
    ):
        raise SourceError("config.toml: site.title must contain 1 to 120 characters")
    email = site.get("email", "")
    phone = site.get("phone", "")
    if (
        not isinstance(email, str)
        or len(email) > 254
        or any(ord(ch) < 32 for ch in email)
    ):
        raise SourceError(
            "config.toml: site.email must be valid text of at most 254 characters"
        )
    if (
        not isinstance(phone, str)
        or len(phone) > 40
        or any(ord(ch) < 32 for ch in phone)
    ):
        raise SourceError(
            "config.toml: site.phone must be valid text of at most 40 characters"
        )
    dark_mode = site.get("dark_mode", False)
    if not isinstance(dark_mode, bool):
        raise SourceError("config.toml: site.dark_mode must be a boolean")
    monospace_font = site.get("monospace_font", False)
    if not isinstance(monospace_font, bool):
        raise SourceError("config.toml: site.monospace_font must be a boolean")
    show_submit_link = site.get("show_submit_link", False)
    if not isinstance(show_submit_link, bool):
        raise SourceError("config.toml: site.show_submit_link must be a boolean")
    show_guestbook_link = site.get("show_guestbook_link", False)
    if not isinstance(show_guestbook_link, bool):
        raise SourceError("config.toml: site.show_guestbook_link must be a boolean")
    show_contact_link = site.get("show_contact_link", False)
    if not isinstance(show_contact_link, bool):
        raise SourceError("config.toml: site.show_contact_link must be a boolean")
    guestbook_config = config.get("guestbook", {})
    if not isinstance(guestbook_config, dict):
        raise SourceError("config.toml: guestbook must be a table")
    guestbook_database = guestbook_config.get("database", "folio-guestbook")
    if not isinstance(guestbook_database, str) or not DATABASE_NAME.fullmatch(guestbook_database):
        raise SourceError("config.toml: guestbook.database must be a valid D1 database name")
    contact_config = config.get("contact", {})
    if not isinstance(contact_config, dict):
        raise SourceError("config.toml: contact must be a table")
    contact_database = contact_config.get("database", "folio-contact")
    if not isinstance(contact_database, str) or not DATABASE_NAME.fullmatch(contact_database):
        raise SourceError("config.toml: contact.database must be a valid D1 database name")
    rss_enabled = site.get("rss_enabled", False)
    if not isinstance(rss_enabled, bool):
        raise SourceError("config.toml: site.rss_enabled must be a boolean")
    if not isinstance(paths, dict):
        raise SourceError("config.toml: project requires a [paths] table")
    if not isinstance(authoring, dict):
        raise SourceError("config.toml: authoring must be a table")
    suggest_filename_labels = authoring.get("suggest_filename_labels", True)
    if not isinstance(suggest_filename_labels, bool):
        raise SourceError("config.toml: authoring.suggest_filename_labels must be a boolean")
    use_image_filename_as_alt = authoring.get("use_image_filename_as_alt", False)
    if not isinstance(use_image_filename_as_alt, bool):
        raise SourceError("config.toml: authoring.use_image_filename_as_alt must be a boolean")
    if not isinstance(deploy, dict):
        deploy = {}
    site_social_links(site)  # validate stored values, including legacy HTTPS URLs
    configured_social = site.get("social", {})
    social_links = {
        key: social_setting_value(key, configured_social.get(key, ""))
        for key, _label in SOCIAL_PLATFORMS
    }
    return {
        "project_dir": str(project_root.resolve()),
        "site_title": site_title,
        "email": email,
        "phone": phone,
        "social_links": social_links,
        "output": paths.get("output", "build"),
        "pages_enabled": deploy.get("provider") == "cloudflare_pages",
        "project_name": deploy.get("project_name", ""),
        "branch": deploy.get("branch", ""),
        "dark_mode": dark_mode,
        "monospace_font": monospace_font,
        "show_submit_link": show_submit_link,
        "show_guestbook_link": show_guestbook_link,
        "show_contact_link": show_contact_link,
        "guestbook_database": guestbook_database,
        "contact_database": contact_database,
        "rss_enabled": rss_enabled,
        "suggest_filename_labels": suggest_filename_labels,
        "use_image_filename_as_alt": use_image_filename_as_alt,
        "has_logo": (project_root / LOGO_SOURCE).is_file(),
        "submissions_database": submission_database(project_root),
    }


@serialize_project_mutation
def save_site_dark_mode(project_root: Path, dark_mode: bool) -> dict[str, Any]:
    """Persist the blog's dark_mode setting in config.toml and return updated settings."""
    root = project_root.resolve()
    config_path = root / "config.toml"
    document = _read_config_document(config_path)
    site_table = document.get("site")
    if not isinstance(site_table, Table):
        raise SourceError("config.toml: project requires a [site] table")
    site_table["dark_mode"] = bool(dark_mode)
    _write_config_document(root, config_path, document)
    return project_settings(root)


@serialize_project_mutation
def save_project_settings(
    project_root: Path,
    *,
    output: str,
    pages_enabled: bool,
    project_name: str,
    branch: str,
    site_title: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    social_links: dict[str, str] | None = None,
    dark_mode: bool | None = None,
    monospace_font: bool | None = None,
    show_submit_link: bool | None = None,
    show_guestbook_link: bool | None = None,
    show_contact_link: bool | None = None,
    rss_enabled: bool | None = None,
    suggest_filename_labels: bool | None = None,
    use_image_filename_as_alt: bool | None = None,
    submissions_database: str | None = None,
    guestbook_database: str | None = None,
    contact_database: str | None = None,
) -> dict[str, Any]:
    root = project_root.resolve()
    config_path = root / "config.toml"
    document = _read_config_document(config_path)

    if not isinstance(output, str) or not output.strip():
        raise SourceError("Build output directory cannot be empty")
    output = output.strip()

    if site_title is not None:
        if (
            not isinstance(site_title, str)
            or not site_title.strip()
            or len(site_title.strip()) > 120
        ):
            raise SourceError("Site title must contain 1 to 120 characters")
        site_title = site_title.strip()

    if submissions_database is not None:
        if not DATABASE_NAME.fullmatch(submissions_database):
            raise SourceError("D1 database name must contain 1 to 64 letters, digits, hyphens, or underscores")
    if guestbook_database is not None:
        if not DATABASE_NAME.fullmatch(guestbook_database):
            raise SourceError("Guestbook D1 database name must contain 1 to 64 letters, digits, hyphens, or underscores")
    if contact_database is not None:
        if not DATABASE_NAME.fullmatch(contact_database):
            raise SourceError("Contact D1 database name must contain 1 to 64 letters, digits, hyphens, or underscores")

    contacts: dict[str, str | None] = {}
    for key, value, limit in (("email", email, 254), ("phone", phone, 40)):
        if value is not None:
            if not isinstance(value, str) or len(value.strip()) > limit or any(
                ord(ch) < 32 for ch in value
            ):
                raise SourceError(
                    f"Site {key} must be valid text of at most {limit} characters"
                )
            contacts[key] = value.strip() or None

    if social_links is not None:
        if not isinstance(social_links, dict):
            raise SourceError("Social links must be a set of URLs")
        supported = {key for key, _label in SOCIAL_PLATFORMS}
        if set(social_links) - supported:
            raise SourceError("Unknown social link field")
        if any(not isinstance(value, str) for value in social_links.values()):
            raise SourceError("Social links must be URLs")
        social_links = {key: value.strip() for key, value in social_links.items()}
        site_social_links({"social": social_links})

    original_config = load_config(root)
    candidate_config = copy.deepcopy(original_config)
    paths = candidate_config.get("paths")
    if not isinstance(paths, dict):
        raise SourceError("config.toml: project requires a [paths] table")
    paths["output"] = output
    output_directory(root, candidate_config)

    if pages_enabled:
        project_name, branch = validate_pages_target(project_name, branch)
        deploy_table = document.get("deploy")
        if deploy_table is None:
            deploy_table = tomlkit.table()
            document["deploy"] = deploy_table
        if not isinstance(deploy_table, Table):
            raise SourceError("config.toml: deploy must be a table")
        deploy_table["provider"] = "cloudflare_pages"
        deploy_table["project_name"] = project_name
        deploy_table["branch"] = branch
    elif isinstance(document.get("deploy"), Table):
        deploy_table = document["deploy"]
        if deploy_table.get("provider") == "cloudflare_pages":
            for key in ("provider", "project_name", "branch"):
                deploy_table.pop(key, None)
            if not deploy_table:
                del document["deploy"]

    if dark_mode is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["dark_mode"] = bool(dark_mode)

    if monospace_font is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["monospace_font"] = bool(monospace_font)

    if show_submit_link is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["show_submit_link"] = bool(show_submit_link)

    if show_guestbook_link is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["show_guestbook_link"] = bool(show_guestbook_link)

    if show_contact_link is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["show_contact_link"] = bool(show_contact_link)

    if rss_enabled is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["rss_enabled"] = bool(rss_enabled)

    if suggest_filename_labels is not None or use_image_filename_as_alt is not None:
        authoring_table = document.get("authoring")
        if authoring_table is None:
            authoring_table = tomlkit.table()
            document["authoring"] = authoring_table
        if not isinstance(authoring_table, Table):
            raise SourceError("config.toml: authoring must be a table")
        if suggest_filename_labels is not None:
            authoring_table["suggest_filename_labels"] = bool(suggest_filename_labels)
        if use_image_filename_as_alt is not None:
            authoring_table["use_image_filename_as_alt"] = bool(use_image_filename_as_alt)

    if site_title is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        site_table["title"] = site_title

    if contacts:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        for key, value in contacts.items():
            if value is None:
                site_table.pop(key, None)
            else:
                site_table[key] = value

    if social_links is not None:
        site_table = document.get("site")
        if not isinstance(site_table, Table):
            raise SourceError("config.toml: project requires a [site] table")
        social_table = site_table.get("social")
        if social_table is None:
            social_table = tomlkit.table()
            site_table["social"] = social_table
        if not isinstance(social_table, Table):
            raise SourceError("config.toml: site.social must be a table")
        for key, _label in SOCIAL_PLATFORMS:
            if social_links.get(key):
                social_table[key] = social_links[key]
            else:
                social_table.pop(key, None)
        if not social_table:
            site_table.pop("social", None)

    paths_table = document.get("paths")
    if not isinstance(paths_table, Table):
        raise SourceError("config.toml: project requires a [paths] table")
    paths_table["output"] = output
    if submissions_database is not None:
        submissions_table = document.get("submissions")
        if submissions_table is None:
            submissions_table = tomlkit.table()
            document["submissions"] = submissions_table
        if not isinstance(submissions_table, Table):
            raise SourceError("config.toml: submissions must be a table")
        submissions_table["database"] = submissions_database
    if guestbook_database is not None:
        guestbook_table = document.get("guestbook")
        if guestbook_table is None:
            guestbook_table = tomlkit.table()
            document["guestbook"] = guestbook_table
        if not isinstance(guestbook_table, Table):
            raise SourceError("config.toml: guestbook must be a table")
        guestbook_table["database"] = guestbook_database
    if contact_database is not None:
        contact_table = document.get("contact")
        if contact_table is None:
            contact_table = tomlkit.table()
            document["contact"] = contact_table
        if not isinstance(contact_table, Table):
            raise SourceError("config.toml: contact must be a table")
        contact_table["database"] = contact_database
    _write_config_document(root, config_path, document)

    return project_settings(root)


@serialize_project_mutation
def save_d1_database(project_root: Path, feature: str, database_name: str) -> dict[str, Any]:
    """Save one service's D1 selection without rewriting other settings."""
    if feature not in {"submissions", "guestbook", "contact"}:
        raise SourceError("Unknown D1 feature")
    if not isinstance(database_name, str) or not DATABASE_NAME.fullmatch(database_name):
        raise SourceError("D1 database name must contain 1 to 64 letters, digits, hyphens, or underscores")
    root = project_root.resolve()
    config_path = root / "config.toml"
    document = _read_config_document(config_path)
    table = document.get(feature)
    if table is None:
        table = tomlkit.table()
        document[feature] = table
    if not isinstance(table, Table):
        raise SourceError(f"config.toml: {feature} must be a table")
    table["database"] = database_name
    _write_config_document(root, config_path, document)
    return project_settings(root)


def create_and_configure_pages_project(
    project_root: Path, project_name: str, branch: str
) -> dict[str, str]:
    """Create a Pages project and select it for explicit future deployments."""
    created = create_pages_project(project_root, project_name, branch)
    try:
        # The remote request can take a while. Preserve settings saved while
        # it was running, and hold the lock through the read and update.
        with project_mutation_lock(project_root):
            current = project_settings(project_root)
            save_project_settings(
                project_root,
                output=current["output"],
                pages_enabled=True,
                project_name=created["name"],
                branch=created["production_branch"],
            )
    except (OSError, SourceError) as exc:
        raise SourceError(
            f"Cloudflare project '{created['name']}' was created, "
            f"but Folio could not save its local settings: {exc}"
        ) from exc
    return created
