from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class ImageReference:
    alt: str
    filename: str


@dataclass(frozen=True)
class MediaReference:
    filename: str
    alt: str = ""


@dataclass(frozen=True)
class AudioReference:
    filename: str
    title: str = ""


@dataclass(frozen=True)
class YouTubeReference:
    video_id: str
    title: str = ""


@dataclass(frozen=True)
class Subitem:
    kind: str
    title: str
    description: str = ""
    text_html: str = ""
    media: tuple[MediaReference, ...] = ()
    audio: tuple[AudioReference, ...] = ()
    videos: tuple[YouTubeReference, ...] = ()
    filename: str = ""
    youtube_id: str = ""


@dataclass(frozen=True)
class Post:
    title: str
    date: date
    timestamp: datetime
    slug: str
    status: str
    summary: str
    short_form: str
    long_form: str
    images: tuple[ImageReference, ...] = ()
    subitems: tuple[Subitem, ...] = ()
