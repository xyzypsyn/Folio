import json
import re
import shutil
import subprocess
from pathlib import Path

from .config import load_config
from .frontmatter import SourceError

DATABASE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
PAGE_SIZE = 50


def submission_database(project_root: Path) -> str:
    section = load_config(project_root).get("submissions", {})
    if not isinstance(section, dict):
        raise SourceError("config.toml: submissions must be a table")
    name = section.get("database", "folio-submissions")
    if not isinstance(name, str) or not DATABASE_NAME.fullmatch(name):
        raise SourceError("config.toml: submissions.database must be a valid D1 database name")
    return name


def list_submissions(project_root: Path, page: int = 1) -> tuple[list[dict], bool]:
    if page < 1:
        raise SourceError("Submission page must be positive")
    wrangler = shutil.which("wrangler")
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    name = submission_database(project_root)
    offset = (page - 1) * PAGE_SIZE
    query = (
        "SELECT id, created_at, data FROM submissions "
        f"ORDER BY created_at DESC LIMIT {PAGE_SIZE + 1} OFFSET {offset}"
    )
    try:
        result = subprocess.run(
            [wrangler, "d1", "execute", name, "--remote", "--command", query, "--json"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"Unable to read submissions through Wrangler: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise SourceError(
            "Wrangler could not read submissions. Check the D1 database name, schema, and login."
            + (f" {detail[-1000:]}" if detail else "")
        )
    try:
        payload = json.loads(result.stdout)
        if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
            raise ValueError("unexpected response")
        rows = payload[0].get("results")
        if not isinstance(rows, list):
            raise ValueError("missing results")
        submissions = []
        for row in rows[:PAGE_SIZE]:
            if not isinstance(row, dict):
                raise ValueError("invalid row")
            data = json.loads(row["data"])
            if not isinstance(data, dict):
                raise ValueError("invalid submission")
            submissions.append({
                "id": str(row["id"]),
                "created_at": str(row["created_at"]),
                "fields": data,
            })
    except (ValueError, KeyError, TypeError) as exc:
        raise SourceError("Wrangler returned an invalid submission list") from exc
    return submissions, len(rows) > PAGE_SIZE
