"""Wrangler-backed setup and status checks for Folio's hosted forms."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .frontmatter import SourceError
from .site_settings import project_settings, save_d1_database
from .submissions import DATABASE_NAME
from .wrangler import find_wrangler, wrangler_environment


FEATURES = {
    "submissions": {
        "label": "Submit",
        "table": "submissions",
        "columns": {"id", "created_at", "rate_key", "data", "handled_at"},
        "migrations": ("0001_submissions.sql", "0003_submissions_retention.sql"),
    },
    "contact": {
        "label": "Contact",
        "table": "contact_messages",
        "columns": {"id", "created_at", "rate_key", "name", "email", "message", "handled_at"},
        "migrations": ("0004_contact.sql",),
    },
    "guestbook": {
        "label": "Guestbook",
        "table": "guestbook_entries",
        "columns": {"id", "created_at", "name", "message", "visibility", "hidden", "rate_key", "handled_at"},
        "migrations": ("0002_guestbook.sql",),
    },
}


def _run(wrangler: str, args: list[str], project_root: Path, timeout: int = 45):
    command = [wrangler, *args]
    options: dict[str, Any] = {
        "cwd": project_root,
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
    }
    environment = wrangler_environment(wrangler)
    if environment is not None:
        options["env"] = environment
    try:
        return subprocess.run(command, **options)
    except subprocess.TimeoutExpired as exc:
        raise SourceError("Wrangler timed out while checking or setting up D1.") from exc
    except OSError as exc:
        raise SourceError(f"Unable to run Wrangler: {exc}") from exc


def _safe_detail(text: str) -> str:
    detail = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    detail = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[redacted]", detail)
    detail = re.sub(
        r"(?i)(api[_-]?token|access[_-]?token|cf_api_token)(\s*[=:]\s*)[^\s,;]+",
        r"\1\2[redacted]",
        detail,
    )
    return detail.strip()[-1600:]


def _database_rows(stdout: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError) as exc:
        raise SourceError("Wrangler returned an invalid D1 database list.") from exc
    if isinstance(payload, dict):
        payload = next(
            (payload[key] for key in ("databases", "result", "data")
             if isinstance(payload.get(key), list)),
            None,
        )
    if not isinstance(payload, list):
        raise SourceError("Wrangler returned an invalid D1 database list.")
    databases = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        name = row.get("name", row.get("database_name"))
        if isinstance(name, str) and name:
            databases.append({"name": name, "id": row.get("uuid", row.get("id", ""))})
    return databases


def _table_columns(wrangler: str, database_name: str, table: str, project_root: Path) -> set[str]:
    try:
        result = _run(
            wrangler,
            ["d1", "execute", database_name, "--remote", "--command", f"PRAGMA table_info({table})", "--json"],
            project_root,
            timeout=30,
        )
    except SourceError:
        return set()
    if result.returncode:
        return set()
    try:
        payload = json.loads(result.stdout)
        rows = payload[0]["results"]
        if not isinstance(rows, list):
            return set()
        return {row["name"] for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)}
    except (ValueError, KeyError, IndexError, TypeError):
        return set()


def wrangler_status(project_root: Path) -> dict[str, Any]:
    """Check Wrangler login and list D1 databases without changing Cloudflare state."""
    wrangler = find_wrangler()
    if wrangler is None:
        return {
            "installed": False,
            "logged_in": False,
            "database_listed": False,
            "databases": [],
            "message": "Wrangler was not found. Install it, then run `wrangler login`.",
        }
    whoami = _run(wrangler, ["whoami"], project_root, timeout=20)
    if whoami.returncode:
        return {
            "installed": True,
            "logged_in": False,
            "database_listed": False,
            "databases": [],
            "message": "Wrangler is installed, but this user is not logged in. Run `wrangler login`.",
        }
    listed = _run(wrangler, ["d1", "list", "--json"], project_root)
    if listed.returncode:
        detail = _safe_detail(listed.stderr or listed.stdout)
        return {
            "installed": True,
            "logged_in": True,
            "database_listed": False,
            "databases": [],
            "message": "Wrangler is logged in, but D1 databases could not be listed."
            + (f" {detail}" if detail else ""),
        }
    databases = _database_rows(listed.stdout)
    settings = project_settings(project_root)
    configured_names = {
        "submissions": settings["submissions_database"],
        "contact": settings["contact_database"],
        "guestbook": settings["guestbook_database"],
    }
    names = {item["name"] for item in databases}
    configured = {}
    for feature, name in configured_names.items():
        found = name in names
        columns = _table_columns(wrangler, name, FEATURES[feature]["table"], project_root) if found else set()
        configured[feature] = {
            "name": name,
            "found": found,
            "schema_ready": FEATURES[feature]["columns"].issubset(columns),
        }
    return {
        "installed": True,
        "logged_in": True,
        "database_listed": True,
        "databases": databases,
        "configured": configured,
        "message": f"Wrangler is logged in. Found {len(databases)} D1 database(s).",
    }


def create_and_initialize_d1(
    project_root: Path, feature: str, database_name: str
) -> dict[str, Any]:
    """Create a new remote D1 database, apply its schema, and save its name."""
    spec = FEATURES.get(feature)
    if spec is None:
        raise SourceError("Unknown D1 feature.")
    if not isinstance(database_name, str) or not DATABASE_NAME.fullmatch(database_name):
        raise SourceError("D1 database name must contain 1 to 64 letters, digits, hyphens, or underscores.")
    root = project_root.resolve()
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install it and run `wrangler login`.")
    whoami = _run(wrangler, ["whoami"], root, timeout=20)
    if whoami.returncode:
        raise SourceError("Wrangler is installed, but this user is not logged in. Run `wrangler login`.")
    listed = _run(wrangler, ["d1", "list", "--json"], root)
    if listed.returncode:
        detail = _safe_detail(listed.stderr or listed.stdout)
        raise SourceError("Wrangler could not list D1 databases before creation."
                          + (f" {detail}" if detail else ""))
    existing = any(item["name"] == database_name for item in _database_rows(listed.stdout))
    if existing:
        columns = _table_columns(wrangler, database_name, spec["table"], root)
        if spec["columns"].issubset(columns):
            save_d1_database(root, feature, database_name)
            return {
                "feature": feature,
                "database_name": database_name,
                "created": False,
                "already_ready": True,
                "migrations": [],
            }
        if columns and not (
            feature == "submissions"
            and (spec["columns"] - {"handled_at"}).issubset(columns)
        ):
            raise SourceError(
                f"D1 database '{database_name}' already has an incomplete {spec['label']} schema. "
                "Folio left it unchanged; inspect the schema before applying migrations."
            )
    else:
        created = _run(wrangler, ["d1", "create", database_name], root, timeout=90)
        if created.returncode:
            detail = _safe_detail(created.stderr or created.stdout)
            raise SourceError("Wrangler could not create the D1 database."
                              + (f" {detail}" if detail else ""))

    migration_root = Path(__file__).resolve().parents[1] / "migrations"
    for filename in spec["migrations"]:
        migration = migration_root / filename
        if not migration.is_file():
            raise SourceError(f"The {spec['label']} D1 schema file is missing: {filename}")
        applied = _run(
            wrangler,
            ["d1", "execute", database_name, "--remote", "--file", str(migration), "--yes"],
            root,
            timeout=90,
        )
        if applied.returncode:
            detail = _safe_detail(applied.stderr or applied.stdout)
            raise SourceError(
                f"Could not apply {filename} to D1 database '{database_name}'. "
                "The database still exists; check Wrangler output and finish its schema setup before use."
                + (f" {detail}" if detail else "")
            )
    save_d1_database(root, feature, database_name)
    return {
        "feature": feature,
        "database_name": database_name,
        "created": not existing,
        "already_ready": False,
        "migrations": list(spec["migrations"]),
    }
