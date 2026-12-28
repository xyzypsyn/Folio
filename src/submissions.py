import json
import queue
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .frontmatter import SourceError
from .wrangler import check_wrangler_login, find_wrangler, wrangler_environment

DATABASE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
PAGE_SIZE = 50
MAX_DIAGNOSTIC_LINES = 100


def _submission_rows(stdout: str) -> tuple[list[dict], bool]:
    try:
        payload = json.loads(stdout)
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
                "handled_at": row.get("handled_at"),
            })
    except (ValueError, KeyError, TypeError) as exc:
        raise SourceError("Wrangler returned an invalid submission list") from exc
    return submissions, len(rows) > PAGE_SIZE


def _safe_diagnostic(line: str) -> str:
    """Keep Wrangler diagnostics useful without echoing likely credentials."""
    line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
    line = "".join(character if character.isprintable() or character == "\t" else " " for character in line)
    line = re.sub(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[redacted]", line)
    line = re.sub(
        r"(?i)(\b(?:api[_ -]?token|token|secret|password|authorization|api[_ -]?key)\b\s*[:=]\s*)(?:bearer\s+)?\S+",
        r"\1[redacted]",
        line,
    )
    return line[:1000]


def stream_submissions(project_root: Path, page: int = 1):
    """Yield status, sanitized Wrangler diagnostics, then results or an error."""
    if page < 1:
        raise SourceError("Submission page must be positive")
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    check_wrangler_login(wrangler, project_root)
    name = submission_database(project_root)
    offset = (page - 1) * PAGE_SIZE
    query = (
        "SELECT id, created_at, data, handled_at FROM submissions "
        f"ORDER BY created_at DESC LIMIT {PAGE_SIZE + 1} OFFSET {offset}"
    )
    command = [wrangler, "d1", "execute", name, "--remote", "--command", query, "--json"]
    yield "status", {"text": f"Checking Wrangler and D1 database {name}…"}
    yield "status", {"text": "Running the remote submissions query…"}
    try:
        options = {
            "cwd": project_root,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        environment = wrangler_environment(wrangler)
        if environment is not None:
            options["env"] = environment
        process = subprocess.Popen(command, **options)
    except OSError as exc:
        raise SourceError(f"Unable to start Wrangler: {exc}") from exc

    diagnostics: queue.Queue[str | None] = queue.Queue()
    stdout_parts: list[str] = []

    def drain_stdout() -> None:
        assert process.stdout is not None
        stdout_parts.append(process.stdout.read())

    def drain_stderr() -> None:
        assert process.stderr is not None
        try:
            for raw_line in process.stderr:
                diagnostics.put(raw_line.rstrip("\r\n"))
        finally:
            diagnostics.put(None)

    stdout_thread = threading.Thread(target=drain_stdout, daemon=True)
    stderr_thread = threading.Thread(target=drain_stderr, daemon=True)
    stdout_thread.start()
    stderr_thread.start()
    deadline = time.monotonic() + 30
    stderr_finished = False
    line_count = 0
    diagnostic_lines: list[str] = []
    try:
        while not stderr_finished or process.poll() is None:
            if time.monotonic() >= deadline:
                process.kill()
                raise SourceError("Wrangler timed out while reading submissions (30 seconds).")
            try:
                line = diagnostics.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                stderr_finished = True
                continue
            if line and line_count < MAX_DIAGNOSTIC_LINES:
                line_count += 1
                safe_line = _safe_diagnostic(line)
                diagnostic_lines.append(safe_line)
                yield "output", {"text": safe_line}
        process.wait(timeout=1)
        stdout_thread.join(timeout=2)
        stderr_thread.join(timeout=2)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()

    stdout = "".join(stdout_parts)
    if process.returncode:
        detail = next((line for line in reversed(diagnostic_lines) if line), "")
        raise SourceError(
            "Wrangler could not read submissions. Check the configured D1 database name and access."
            + (f" {detail[-1000:]}" if detail else "")
        )
    records, has_next = _submission_rows(stdout)
    yield "complete", {"records": records, "has_next": has_next, "page": page}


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
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    check_wrangler_login(wrangler, project_root)
    name = submission_database(project_root)
    offset = (page - 1) * PAGE_SIZE
    query = (
        "SELECT id, created_at, data, handled_at FROM submissions "
        f"ORDER BY created_at DESC LIMIT {PAGE_SIZE + 1} OFFSET {offset}"
    )
    try:
        options = {
            "cwd": project_root,
            "capture_output": True,
            "text": True,
            "timeout": 30,
            "check": False,
        }
        environment = wrangler_environment(wrangler)
        if environment is not None:
            options["env"] = environment
        result = subprocess.run(
            [wrangler, "d1", "execute", name, "--remote", "--command", query, "--json"],
            **options,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"Unable to read submissions through Wrangler: {exc}") from exc
    if result.returncode:
        detail = "\n".join(
            _safe_diagnostic(line)
            for line in (result.stderr or result.stdout).splitlines()
        ).strip()[-1000:]
        raise SourceError(
            "Wrangler could not read submissions. Check the configured D1 database name/binding, schema, and Cloudflare access."
            + (f" {detail[-1000:]}" if detail else "")
        )
    return _submission_rows(result.stdout)


def export_submissions(project_root: Path) -> list[dict]:
    records = []
    page = 1
    while True:
        rows, has_next = list_submissions(project_root, page)
        records.extend(rows)
        if not has_next:
            return records
        page += 1


def mark_submission_handled(project_root: Path, submission_id: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", submission_id):
        raise SourceError("Invalid submission ID")
    wrangler = find_wrangler()
    if wrangler is None:
        raise SourceError("Wrangler was not found. Install Wrangler and log in.")
    check_wrangler_login(wrangler, project_root)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    sql = ("UPDATE submissions SET handled_at = '" + timestamp +
           f"' WHERE id = '{submission_id}'")
    options = {"cwd": project_root, "capture_output": True, "text": True,
               "timeout": 30, "check": False}
    environment = wrangler_environment(wrangler)
    if environment is not None:
        options["env"] = environment
    try:
        result = subprocess.run(
            [wrangler, "d1", "execute", submission_database(project_root),
             "--remote", "--command", sql, "--json"], **options,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"Could not update the submission: {exc}") from exc
    if result.returncode:
        raise SourceError("Could not mark the submission handled. Check its database and Wrangler login.")
