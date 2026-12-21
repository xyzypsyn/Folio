"""Locate Wrangler in common GUI-session Node.js install locations."""

import os
import shutil
import subprocess
from pathlib import Path


def find_wrangler() -> str | None:
    found = shutil.which("wrangler")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".local/bin/wrangler",
        home / ".npm-global/bin/wrangler",
        home / ".volta/bin/wrangler",
        home / ".config/yarn/global/node_modules/.bin/wrangler",
    ]
    candidates.extend((home / ".nvm/versions/node").glob("*/bin/wrangler"))
    candidates.extend(Path(part) / "wrangler" for part in os.environ.get("NPM_CONFIG_PREFIX", "").split(os.pathsep) if part)
    return next((str(path) for path in candidates if path.is_file() and os.access(path, os.X_OK)), None)


def wrangler_environment(executable: str) -> dict[str, str] | None:
    """Make Node beside a GUI-discovered Wrangler visible to its shebang."""
    current_path = os.environ.get("PATH", "")
    executable_dir = str(Path(executable).parent)
    if executable_dir in current_path.split(os.pathsep):
        return None
    path = os.pathsep.join(part for part in (executable_dir, current_path) if part)
    return {**os.environ, "PATH": path}


def check_wrangler_login(executable: str, cwd: Path) -> None:
    try:
        kwargs = {
            "cwd": cwd,
            "capture_output": True,
            "text": True,
            "timeout": 15,
            "check": False,
        }
        environment = wrangler_environment(executable)
        if environment is not None:
            kwargs["env"] = environment
        result = subprocess.run([executable, "whoami"], **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        from .frontmatter import SourceError
        raise SourceError(f"Could not check Wrangler login: {exc}") from exc
    if result.returncode:
        from .frontmatter import SourceError
        detail = (result.stderr or result.stdout).strip()
        raise SourceError("Wrangler is installed but Folio is not logged in. Run `wrangler login` in the same user account." + (f" {detail[-1000:]}" if detail else ""))
