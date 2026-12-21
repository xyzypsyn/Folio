import json
import queue
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from .builder import build
from .config import load_config, output_directory
from .frontmatter import SourceError
from .wrangler import find_wrangler, wrangler_environment


_PROJECT_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\Z")


def _wrangler_executable() -> str | None:
    # Keep PATH lookup first for shells and tests, then cover GUI sessions that
    # do not inherit nvm, Volta, or other per-user Node install paths.
    return shutil.which("wrangler") or find_wrangler()


def _run_wrangler(command: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    options = {
        "cwd": cwd,
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
    }
    environment = wrangler_environment(command[0])
    if environment is not None:
        options["env"] = environment
    return subprocess.run(command, **options)


def validate_pages_target(project_name: object, branch: object) -> tuple[str, str]:
    if not isinstance(project_name, str) or not _PROJECT_NAME.fullmatch(project_name):
        raise SourceError(
            "Cloudflare Pages project name must contain lowercase letters, digits, or hyphens"
        )
    if not isinstance(branch, str) or not branch.strip():
        raise SourceError("Cloudflare Pages production branch must not be empty")
    return project_name, branch.strip()


def create_pages_project(project_root: Path, project_name: str, branch: str) -> dict[str, str]:
    """Create a Direct Upload Pages project without deploying site content."""
    project_name, branch = validate_pages_target(project_name, branch)
    wrangler = _wrangler_executable()
    if wrangler is None:
        raise SourceError("Wrangler CLI was not found. Install Wrangler and run `wrangler login`.")
    if any(item["name"] == project_name for item in list_pages_projects(project_root)):
        raise SourceError(f"Cloudflare Pages project '{project_name}' already exists")
    command = [
        wrangler, "pages", "project", "create", project_name,
        "--production-branch", branch,
    ]
    try:
        result = _run_wrangler(command, cwd=project_root.resolve(), timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise SourceError("Wrangler project creation timed out after 60 seconds") from exc
    except OSError as exc:
        raise SourceError(f"Unable to run Wrangler: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise SourceError(
            "Wrangler could not create the Pages project."
            + (f" {detail[-4000:]}" if detail else "")
        )
    domain = ""
    try:
        listed = _run_wrangler(
            [wrangler, "pages", "project", "list", "--json"],
            cwd=project_root.resolve(),
            timeout=30,
        )
        if listed.returncode == 0:
            projects = json.loads(listed.stdout)
            if isinstance(projects, dict):
                projects = next(
                    (projects[key] for key in ("projects", "result", "data")
                     if isinstance(projects.get(key), list)),
                    [],
                )
            for item in projects:
                if not isinstance(item, dict):
                    continue
                name = item.get("name", item.get("Project Name"))
                if name == project_name:
                    domains = item.get("domains", item.get("Project Domains", ""))
                    if isinstance(domains, str):
                        domain = next(
                            (part.strip() for part in domains.split(",")
                             if part.strip().endswith(".pages.dev")),
                            "",
                        )
                    elif isinstance(domains, list):
                        domain = next(
                            (part for part in domains if isinstance(part, str)
                             and part.endswith(".pages.dev")),
                            "",
                        )
                    break
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        pass
    return {"name": project_name, "production_branch": branch, "domain": domain}


def _redact_deployment_line(line: str) -> str:
    line = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[redacted]", line)
    line = re.sub(
        r"(?i)(api[_-]?token|access[_-]?token|cf_api_token)(\s*[=:]\s*)[^\s,;]+",
        r"\1\2[redacted]",
        line,
    )
    return line


def deploy_pages(project_root: Path) -> str:
    root = project_root.resolve()
    config = load_config(root)
    deploy_config = config.get("deploy")
    if not isinstance(deploy_config, dict):
        raise SourceError(
            "config.toml: add a [deploy] table with provider, project_name, and branch"
        )
    if deploy_config.get("provider") != "cloudflare_pages":
        raise SourceError("config.toml: deploy.provider must be 'cloudflare_pages'")
    try:
        project_name, branch = validate_pages_target(
            deploy_config.get("project_name"), deploy_config.get("branch")
        )
    except SourceError as exc:
        raise SourceError(f"config.toml: invalid Cloudflare Pages target: {exc}") from exc
    wrangler = _wrangler_executable()
    if wrangler is None:
        raise SourceError(
            "Wrangler CLI was not found in PATH. Install Wrangler and run `wrangler login`."
        )
    build(root)
    output_dir = output_directory(root, config)
    if not output_dir.is_dir():
        raise SourceError(f"{output_dir}: configured build output directory is missing")
    command = [
        wrangler, "pages", "deploy", str(output_dir), "--project-name", project_name,
        "--branch", branch,
    ]
    try:
        result = _run_wrangler(command, cwd=root, timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise SourceError("Wrangler deployment timed out after 5 minutes") from exc
    except OSError as exc:
        raise SourceError(f"Unable to run Wrangler: {exc}") from exc
    output = "\n".join(
        line.strip()
        for line in (result.stdout, result.stderr)
        if isinstance(line, str) and line.strip()
    )
    if result.returncode:
        detail = output[-6000:] if output else "Wrangler returned no error details."
        raise SourceError(
            f"Wrangler deployment failed with exit code {result.returncode}:\n{detail}"
        )
    return output[-6000:] if output else "Wrangler deployment completed successfully."


def deploy_pages_stream(
    project_root: Path,
    on_output: Callable[[str], None],
) -> str:
    root = project_root.resolve()
    config = load_config(root)
    deploy_config = config.get("deploy")
    if not isinstance(deploy_config, dict):
        raise SourceError(
            "config.toml: add a [deploy] table with provider, project_name, and branch"
        )
    if deploy_config.get("provider") != "cloudflare_pages":
        raise SourceError("config.toml: deploy.provider must be 'cloudflare_pages'")

    try:
        project_name, branch = validate_pages_target(
            deploy_config.get("project_name"),
            deploy_config.get("branch"),
        )
    except SourceError as exc:
        raise SourceError(f"config.toml: invalid Cloudflare Pages target: {exc}") from exc

    wrangler = _wrangler_executable()
    if wrangler is None:
        raise SourceError(
            "Wrangler CLI was not found in PATH. Install Wrangler and run `wrangler login`."
        )

    on_output("Building the published site…")
    build(root)
    output_dir = output_directory(root, config)
    if not output_dir.is_dir():
        raise SourceError(f"{output_dir}: configured build output directory is missing")

    command = [
        wrangler,
        "pages",
        "deploy",
        str(output_dir),
        "--project-name",
        project_name,
        "--branch",
        branch,
    ]
    on_output("Starting Wrangler Pages deployment…")
    options = {
        "cwd": root,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
    }
    environment = wrangler_environment(wrangler)
    if environment is not None:
        options["env"] = environment
    try:
        process = subprocess.Popen(command, **options)
    except OSError as exc:
        raise SourceError(f"Unable to run Wrangler: {exc}") from exc

    output_queue: queue.Queue[str | None] = queue.Queue()

    def collect_output() -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                output_queue.put(line.rstrip("\r\n"))
        finally:
            output_queue.put(None)

    reader = threading.Thread(target=collect_output, daemon=True)
    reader.start()
    output_lines: deque[str] = deque(maxlen=250)
    started = time.monotonic()
    while True:
        try:
            line = output_queue.get(timeout=0.25)
        except queue.Empty:
            if time.monotonic() - started > 300:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise SourceError("Wrangler deployment timed out after 5 minutes")
            continue
        if line is None:
            break
        if line.strip():
            safe_line = _redact_deployment_line(line.strip())
            output_lines.append(safe_line)
            on_output(safe_line)
    reader.join(timeout=1)
    return_code = process.wait()
    output = "\n".join(output_lines)
    if return_code:
        detail = output[-6000:] if output else "Wrangler returned no error details."
        raise SourceError(
            f"Wrangler deployment failed with exit code {return_code}:\n{detail}"
        )
    return output[-6000:] if output else "Wrangler deployment completed successfully."


def list_pages_projects(project_root: Path) -> list[dict[str, str]]:
    root = project_root.resolve()
    wrangler = _wrangler_executable()
    if wrangler is None:
        raise SourceError(
            "Wrangler CLI was not found in PATH. Install Wrangler and run `wrangler login`."
        )
    try:
        result = _run_wrangler(
            [wrangler, "pages", "project", "list", "--json"],
            cwd=root,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceError("Wrangler project listing timed out after 30 seconds") from exc
    except OSError as exc:
        raise SourceError(f"Unable to run Wrangler: {exc}") from exc

    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise SourceError(
            "Wrangler could not list Pages projects. Run `wrangler login` first."
            + (f"\n{detail[-4000:]}" if detail else "")
        )
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SourceError("Wrangler returned invalid JSON while listing projects") from exc

    if isinstance(value, dict):
        for key in ("projects", "result", "data"):
            if isinstance(value.get(key), list):
                value = value[key]
                break
    if not isinstance(value, list):
        raise SourceError("Wrangler returned an unexpected Pages project list")

    projects: dict[str, dict[str, str]] = {}
    for item in value:
        if not isinstance(item, dict):
            continue
        name = item.get(
            "name",
            item.get("project_name", item.get("Project Name")),
        )
        branch = item.get(
            "production_branch",
            item.get(
                "productionBranch",
                item.get("Production Branch", ""),
            ),
        )
        if isinstance(name, str) and name:
            projects[name] = {
                "name": name,
                "production_branch": branch if isinstance(branch, str) else "",
            }
    return [projects[name] for name in sorted(projects)]
