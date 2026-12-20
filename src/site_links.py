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


def site_social_links(site: dict) -> list[dict[str, str]]:
    configured = site.get("social", {})
    if not isinstance(configured, dict):
        raise SourceError("config.toml: site.social must be a table")
    links = []
    for key, label in SOCIAL_PLATFORMS:
        url = configured.get(key, "")
        if not isinstance(url, str) or len(url) > 300 or any(char.isspace() for char in url):
            raise SourceError(f"config.toml: site.social.{key} must be a URL of at most 300 characters")
        if not url:
            continue
        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise SourceError(f"config.toml: site.social.{key} must be a full HTTPS URL") from exc
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise SourceError(f"config.toml: site.social.{key} must be a full HTTPS URL")
        links.append({"key": key, "label": label, "url": url})
    return links
