"""Owner-side access to the optional remote guestbook database."""

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .frontmatter import SourceError
from .submissions import DATABASE_NAME
from .wrangler import check_wrangler_login, find_wrangler, wrangler_environment

ENTRY_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def guestbook_database(project_root: Path) -> str:
    section = load_config(project_root).get("guestbook", {})
    if not isinstance(section, dict):
        raise SourceError("config.toml: guestbook must be a table")
    name = section.get("database", "folio-guestbook")
    if not isinstance(name, str) or not DATABASE_NAME.fullmatch(name):
        raise SourceError("config.toml: guestbook.database must be a valid D1 database name")
    return name


def _query(project_root: Path, sql: str) -> list[dict]:
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    check_wrangler_login(wrangler, project_root)
    command = [wrangler, "d1", "execute", guestbook_database(project_root),
               "--remote", "--command", sql, "--json"]
    options = {"cwd": project_root, "capture_output": True, "text": True,
               "timeout": 30, "check": False}
    environment = wrangler_environment(wrangler)
    if environment is not None:
        options["env"] = environment
    try:
        result = subprocess.run(command, **options)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"Could not reach the guestbook database: {exc}") from exc
    if result.returncode:
        raise SourceError("Could not access the guestbook database. Check its name, schema, and Wrangler login.")
    try:
        payload = json.loads(result.stdout)
        rows = payload[0]["results"]
        if not isinstance(rows, list):
            raise ValueError
        return rows
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise SourceError("Wrangler returned an invalid guestbook response") from exc


def list_guestbook(project_root: Path, page: int = 1) -> tuple[list[dict], bool]:
    if page < 1 or page > 10000:
        raise SourceError("Guestbook page must be between 1 and 10000")
    rows = _query(project_root,
        "SELECT id, created_at, name, message, visibility, hidden, handled_at "
        "FROM guestbook_entries ORDER BY created_at DESC, id DESC "
        f"LIMIT 51 OFFSET {(page - 1) * 50}")
    return rows[:50], len(rows) > 50


def export_guestbook(project_root: Path) -> list[dict]:
    records = []
    page = 1
    while True:
        rows, has_next = list_guestbook(project_root, page)
        records.extend(rows)
        if not has_next:
            return records
        page += 1


def update_guestbook_entry(project_root: Path, entry_id: str, action: str) -> None:
    if not ENTRY_ID.fullmatch(entry_id):
        raise SourceError("Invalid guestbook entry ID")
    if action == "hide":
        sql = f"UPDATE guestbook_entries SET hidden = 1 WHERE id = '{entry_id}' AND visibility = 'public'"
    elif action == "show":
        sql = f"UPDATE guestbook_entries SET hidden = 0 WHERE id = '{entry_id}' AND visibility = 'public'"
    elif action == "handled":
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        sql = ("UPDATE guestbook_entries SET handled_at = '" + timestamp +
               f"' WHERE id = '{entry_id}' AND visibility = 'private'")
    else:
        raise SourceError("Unknown guestbook action")
    _query(project_root, sql)
