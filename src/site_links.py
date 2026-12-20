import re
from urllib.parse import urlsplit

from .frontmatter import SourceError


SOCIAL_PLATFORMS = (
    ("website", "Website"),
    ("instagram", "Instagram"),
    ("x", "X"),
    ("bluesky", "Bluesky"),
    ("youtube", "YouTube"),
    ("tiktok", "TikTok"),
)

HANDLE_PATTERNS = {
    "instagram": re.compile(r"[A-Za-z0-9._]{1,30}"),
    "x": re.compile(r"[A-Za-z0-9_]{1,15}"),
    "bluesky": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?"),
    "youtube": re.compile(r"[A-Za-z0-9._-]{1,100}"),
    "tiktok": re.compile(r"[A-Za-z0-9._-]{1,100}"),
}

PROFILE_BASES = {
    "instagram": "https://www.instagram.com/{handle}/",
    "x": "https://x.com/{handle}",
    "bluesky": "https://bsky.app/profile/{handle}",
    "youtube": "https://www.youtube.com/@{handle}",
    "tiktok": "https://www.tiktok.com/@{handle}",
}


def _full_https_url(key: str, value: str) -> str | None:
    if not value.lower().startswith("https://"):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise SourceError(f"config.toml: site.social.{key} must be a valid HTTPS URL") from exc
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise SourceError(f"config.toml: site.social.{key} must be a full HTTPS URL")
    return value


def _handle(key: str, value: str) -> str:
    normalized = value.strip().removeprefix("@").strip()
    pattern = HANDLE_PATTERNS[key]
    if not normalized or pattern.fullmatch(normalized) is None:
        raise SourceError(
            f"config.toml: site.social.{key} must be an @ handle"
        )
    return normalized


def social_setting_value(key: str, value: str) -> str:
    """Return a settings-form value, converting legacy profile URLs to handles."""
    if key == "website" or not value.startswith("https://"):
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = [part for part in parsed.path.split("/") if part]
    if key == "instagram" and host == "instagram.com" and path:
        return path[0].removeprefix("@")
    if key == "x" and host in {"x.com", "twitter.com"} and path:
        return path[0].removeprefix("@")
    if key == "bluesky" and host == "bsky.app" and len(path) == 2 and path[0] == "profile":
        return path[1].removeprefix("@")
    if key == "youtube" and host == "youtube.com" and path and path[0].startswith("@"):
        return path[0].removeprefix("@")
    if key == "tiktok" and host == "tiktok.com" and path and path[0].startswith("@"):
        return path[0].removeprefix("@")
    return value


def site_social_links(site: dict) -> list[dict[str, str]]:
    configured = site.get("social", {})
    if not isinstance(configured, dict):
        raise SourceError("config.toml: site.social must be a table")
    links = []
    for key, label in SOCIAL_PLATFORMS:
        value = configured.get(key, "")
        if not isinstance(value, str) or len(value) > 300 or any(char.isspace() for char in value):
            raise SourceError(f"config.toml: site.social.{key} must be a handle or URL of at most 300 characters")
        if not value:
            continue
        url = _full_https_url(key, value)
        if url is None:
            if key == "website":
                raise SourceError("config.toml: site.social.website must be a full HTTPS URL")
            handle = _handle(key, value)
            url = PROFILE_BASES[key].format(handle=handle)
        links.append({"key": key, "label": label, "url": url})
    return links
