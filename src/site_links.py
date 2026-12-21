import re
from urllib.parse import urlsplit

from .frontmatter import SourceError


SOCIAL_PLATFORMS = (
    ("website", "Website"),
    ("instagram", "Instagram"),
    ("x", "X"),
    ("youtube", "YouTube"),
    ("discord", "Discord"),
    ("substack", "Substack"),
)

AT_HANDLE_PLATFORMS = {"instagram", "x", "youtube"}

HANDLE_PATTERNS = {
    "instagram": re.compile(r"[A-Za-z0-9._]{1,30}"),
    "x": re.compile(r"[A-Za-z0-9_]{1,15}"),
    "youtube": re.compile(r"[A-Za-z0-9._-]{1,100}"),
    "substack": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"),
}

PROFILE_BASES = {
    "instagram": "https://www.instagram.com/{handle}/",
    "x": "https://x.com/{handle}",
    "youtube": "https://www.youtube.com/@{handle}",
    "substack": "https://{handle}.substack.com",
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
    if key == "website":
        return value
    if not value.startswith("https://"):
        if key == "substack" and value.lower().endswith(".substack.com"):
            return "@" + value.rsplit(".", 2)[0].removeprefix("@")
        if key in AT_HANDLE_PLATFORMS | {"substack"} and value:
            return "@" + value.strip().removeprefix("@")
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = [part for part in parsed.path.split("/") if part]
    if key == "youtube" and host == "youtube.com" and path and path[0].startswith("@"):
        return "@" + path[0].removeprefix("@")
    if key == "instagram" and host == "instagram.com" and path:
        return "@" + path[0].removeprefix("@")
    if key == "x" and host in {"x.com", "twitter.com"} and path:
        return "@" + path[0].removeprefix("@")
    if key == "substack" and host.endswith(".substack.com"):
        return "@" + host.removesuffix(".substack.com")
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
        display = label
        display_text = label
        if key == "discord" and url:
            host = (urlsplit(url).hostname or "").lower()
            if not (host == "discord.gg" or host.endswith(".discord.gg") or host == "discord.com" or host.endswith(".discord.com")):
                raise SourceError("config.toml: site.social.discord must be a Discord invite or profile URL")
        if url is None:
            if key == "website":
                raise SourceError("config.toml: site.social.website must be a full HTTPS URL")
            if key == "discord":
                value = value.strip()
                if value.startswith("https://"):
                    parsed = urlsplit(value)
                    if parsed.hostname and (parsed.hostname == "discord.gg" or parsed.hostname.endswith(".discord.gg")):
                        url = value
                    elif parsed.hostname in {"discord.com", "www.discord.com"}:
                        url = value
                    else:
                        raise SourceError("config.toml: site.social.discord must be a Discord invite or profile URL")
                elif value.startswith("@"):
                    username = value[1:]
                    if not re.fullmatch(r"[A-Za-z0-9_.]{2,32}", username):
                        raise SourceError("config.toml: site.social.discord username is invalid")
                    url = ""
                    display_text = value
                else:
                    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", value):
                        raise SourceError("config.toml: site.social.discord must be an @ username, invite code, or link")
                    url = f"https://discord.gg/{value}"
                    display_text = f"discord.gg/{value}"
            else:
                handle = _handle(key, value)
                url = PROFILE_BASES[key].format(handle=handle)
        if key in AT_HANDLE_PLATFORMS | {"substack"}:
            friendly = social_setting_value(key, value)
            if friendly.startswith("@"):
                display_text = friendly
        elif key == "website" and url:
            display_text = (urlsplit(url).hostname or label).removeprefix("www.")
        elif key == "discord" and url:
            parsed = urlsplit(url)
            path = parsed.path.strip("/")
            if parsed.hostname == "discord.gg" and path:
                display_text = f"discord.gg/{path}"
        links.append({"key": key, "label": display, "display": display_text, "url": url})
    return links
