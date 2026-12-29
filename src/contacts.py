"""Owner-side access to the optional remote contact inbox."""

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .frontmatter import SourceError
from .submissions import DATABASE_NAME, PAGE_SIZE
from .wrangler import check_wrangler_login, find_wrangler, wrangler_environment

CONTACT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def contact_database(project_root: Path) -> str:
    section = load_config(project_root).get("contact", {})
    if not isinstance(section, dict):
        raise SourceError("config.toml: contact must be a table")
    name = section.get("database", "folio-contact")
    if not isinstance(name, str) or not DATABASE_NAME.fullmatch(name):
        raise SourceError("config.toml: contact.database must be a valid D1 database name")
    return name


def _query(project_root: Path, sql: str) -> list[dict]:
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    check_wrangler_login(wrangler, project_root)
    command = [wrangler, "d1", "execute", contact_database(project_root),
               "--remote", "--command", sql, "--json"]
    options = {"cwd": project_root, "capture_output": True, "text": True,
               "timeout": 30, "check": False}
    environment = wrangler_environment(wrangler)
    if environment is not None:
        options["env"] = environment
    try:
        result = subprocess.run(command, **options)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"Could not reach the Contact database: {exc}") from exc
    if result.returncode:
        raise SourceError("Could not access the Contact database. Check its name, schema, and Wrangler login.")
    try:
        payload = json.loads(result.stdout)
        rows = payload[0]["results"]
        if not isinstance(rows, list):
            raise ValueError
        return rows
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise SourceError("Wrangler returned an invalid Contact response") from exc


def list_contact(project_root: Path, page: int = 1) -> tuple[list[dict], bool]:
    if page < 1 or page > 10000:
        raise SourceError("Contact page must be between 1 and 10000")
    rows = _query(
        project_root,
        "SELECT id, created_at, name, email, message, handled_at "
        "FROM contact_messages ORDER BY created_at DESC, id DESC "
        f"LIMIT {PAGE_SIZE + 1} OFFSET {(page - 1) * PAGE_SIZE}",
    )
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def export_contact(project_root: Path) -> list[dict]:
    records = []
    page = 1
    while True:
        rows, has_next = list_contact(project_root, page)
        records.extend(rows)
        if not has_next:
            return records
        page += 1


def mark_contact_handled(project_root: Path, entry_id: str) -> None:
    if not CONTACT_ID.fullmatch(entry_id):
        raise SourceError("Invalid Contact message ID")
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    _query(
        project_root,
        "UPDATE contact_messages SET handled_at = '" + timestamp +
        f"' WHERE id = '{entry_id}'",
    )
