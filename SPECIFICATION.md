# Folio — Static Site Generator Specification

## Purpose and current scope

This local-first Python program turns dated post records and local media into
a static journal for Cloudflare Pages. The build places the five newest posts
in `index.html` and generates static archive pages in batches of ten. The
“Load older posts” link uses `z.js` to fetch and append the next archive page,
while remaining a normal page link when JavaScript is unavailable. Posts
contain ordered subitems rendered through shared templates and a stylesheet.
A local `z.js` script also adds the image lightbox.

Implemented subitems are text, image gallery, MP3 audio, documents, and
YouTube video embeds. HTML documents are copied as numbered media files and
linked from the post to open in a new tab; each may have an optional link title
and description. TXT documents are rendered inside their post subitem, while
PDF documents remain document links. YouTube embeds use the
`youtube-nocookie.com` privacy-enhanced domain; users manage upload and
visibility in YouTube separately. Public local serving is out of scope. The
local browser-based Folio app creates source records and previews the build.

An audio subitem can store a `media` list of MP3 records, each with a `file`
and optional `title`. Earlier projects with one `file` and optional item title
remain readable as one-track items. The editor combines consecutive older
one-file audio items when opening them because those records do not identify
which files came from one selection; saving converts that run to the grouped
format. A YouTube subitem stores a `videos` list of video IDs and optional
per-video titles. Earlier items with one `video_id` remain readable as
single-video items; their former item title becomes that video's title when
opened in the editor.

## Repository layout

```text
content/
  posts/                  # UTF-8 .txt records
  media/
    vv/                   # sequentially named source media
    manifest.json         # media ID registry
src/                      # parser, models, build and CLI
templates/index.html.jinja
static/z.css
static/z.js
tests/
build/                    # default generated output; deploy this directory only
```

## Post records

Each `.txt` post has YAML front matter. The required fields are a unique
lowercase `slug` and either a `timestamp` or legacy `date` (ISO `YYYY-MM-DD`).
New records use a UTC ISO 8601 `timestamp` with seconds; a legacy date-only
record is interpreted as midnight UTC. The post `title` is optional. `status`
may be `published` or `draft` and defaults to `draft`; `summary` is optional.

New posts use an ordered `items` list:

```yaml
---
title: "A day by the river" # optional
timestamp: "2026-12-16T16:30:23Z"
slug: river-day
status: published
summary: "A short preview."
items:
  - type: text
    title: "A note"
    text: |
      Text supports **Markdown** and links.
  - type: gallery
    title: "River photographs"
    media:
      - file: "00001.jpg"
        alt: "The river at noon"
  - type: audio
    title: "Field recording"
    file: "00002.mp3"
  - type: document
    title: "Long-form document"
    file: "00003.pdf"
  - type: youtube
    title: "Interview clips"
    videos:
      - video_id: "abcdefghijk"
        title: "The introduction"
      - video_id: "lmnopqrstuv"
---
```

Supported item types:

- `text`: Markdown source rendered with raw HTML escaped. Item titles are
  optional. The authoring API can also accept clipboard HTML, which is
  sanitized to an allowlist of semantic formatting tags. In the editor this
  is the **Text** item.
- **HTML code** is stored as a text item with an `html` source field and
  rendered after sanitization. It is a separate selectable item type in the
  browser editor, including when hosted in the GTK desktop shell. Literal
  HTML typed into a Text item's source is
  escaped and shown as text.
- `gallery`: ordered list of images with per-image alt text.
- `audio`: one `.mp3` rendered using native browser controls.
- `document`: a `.txt`, `.pdf`, or `.html` file. TXT is Markdown-rendered as
  subitem content. PDF is linked from the post. HTML is linked to open in a
  new tab and supports optional `title` and `description` fields.
- `youtube`: an ordered list of one or more YouTube video IDs, with an optional
  item title and optional title for each video. The builder emits a responsive
  iframe for each using `https://www.youtube-nocookie.com/embed/<id>`; unlisted
  visibility is configured in YouTube, not by the site.

The parser rejects unsupported types, malformed media IDs, and invalid item
data. Item order is preserved in the generated page. Gallery alt text remains
available to assistive technology but is not rendered as a visible caption.

For compatibility, the parser still accepts the original body format with
`## Short form`, `## Long form`, and optional `## Images`; it converts those
sections to the same subitem model. New authoring should use `items`.

## Media registry

Every media file lives directly in `content/media/vv/` and is named with a
five-digit ID and extension: `00001.jpg`, `00002.mp3`, etc. IDs are permanent:
never rename an assigned file or reuse its number. The extension determines
the media subtype; web-ready image types are JPG/JPEG, PNG, WebP, and GIF.
BMP, TIFF, HEIC/HEIF, and AVIF uploads are converted to WebP by the authoring
tool. JPEG and WebP uploads are optimized as WebP; other still images are
converted when orientation, dimensions, or size need adjusting. Web output resizes still
images so the longest side is at most 2048 pixels while preserving aspect
ratio. Processed still images and preserved animated GIFs are limited to 5 MiB
each; image imports may be up to 150 MiB. Build-time optimization leaves source
media in the project untouched.
Audio is MP3; documents are TXT, PDF, or HTML.

`content/media/manifest.json` has an `assets` array. Each entry contains:

```json
{
  "file": "00001.jpg",
  "type": "image",
  "title": "River at noon",
  "post": "river-day"
}
```

The manifest is the registry for the authoring API and local app. It also
stores `last_allocated_id`, a high-water mark that prevents reuse after assets
are removed. Media IDs range from `00001` through `99999`, independently of
the deployed file-count limit. The authoring API imports files into `vv/`,
writes matching manifest records, and creates the post record with rollback if
a write fails. It accepts Markdown or sanitized clipboard HTML for text, and
multiple file paths for gallery entries. The generator verifies uniqueness,
file existence, item type, and owning-post slug. It copies only media
referenced by published posts, so unreferenced source files do not consume
deployed file slots.
Every file directly under `content/media/vv/` must have a manifest entry, and
every manifest entry must point to an existing file.

## Build contract

`python generator.py build`:

1. reads `config.toml`, all post records, and the media manifest;
2. validates every post, including drafts, and referenced media before
   replacing output;
3. rejects duplicate slugs and invalid or missing media references;
4. sorts published posts by descending timestamp, then slug;
5. renders the first three published entries open and older entries closed;
6. copies referenced media and local CSS/JavaScript to the configured output
   directory (default `build/`); and
7. writes a reproducible `index.html` there.

The same input files must produce the same output. Build errors must identify
the source post or asset and must not publish a partially rendered site.
The build counts all generated files and rejects output above `build.max_files`
in `config.toml` (20,000 by default). No individual deployed file may exceed
26,214,400 bytes (25 MiB); the build rejects oversized generated assets before
replacing the existing output. The output path is set in `config.toml` as
`[paths].output` and defaults to `build/`.
`python generator.py clean` removes generated output.

The explicit `folio empty-site --yes` action atomically replaces the published
output with an empty index and can show an optional escaped message. By
default, it removes source posts, media, and post history after the empty build
succeeds; `--keep-data` preserves those files. Site settings and branding stay
in place, and media ID allocation history remains reserved. This action does
not deploy to Cloudflare Pages.

The optional `site.rss_enabled` setting generates `z.xml` with links, titles,
publication dates, and optional summaries for published posts. The generated
site header links to the feed beside the site title. Draft-inclusive local
previews still list only published posts in the feed. RSS entries do not
include media enclosures.

## Generated HTML and visual structure

Every post uses the same structure:

```html
<article class="post" id="2026-12-16-river-day">
  <header class="post-header">
    <time datetime="2026-12-16T16:30:23+00:00">12-16-26 16:30:23 UTC</time>
    <h2 class="post-title">A day by the river</h2>
  </header>
  <div class="post-body">
    <section class="subitem subitem--text">...</section>
    <section class="subitem subitem--gallery">...</section>
  </div>
</article>
```

The date displays `MM-DD-YY HH:MM:SS UTC`; machine timestamps and anchors use
ISO dates. Post and subitem titles are optional. A gallery can have one group
title, while per-image alt text is not displayed as a caption. Every subitem
uses a shared wrapper with type-specific content inside. Image galleries use
compact thumbnails and an accessible lightbox with previous/next navigation,
Escape/backdrop close, and focus restoration. `z.css` provides responsive
layout, visible keyboard focus, readable spacing, and constrained media. No
analytics or remote fonts are used; YouTube embeds are the only remote media
and may contact YouTube when loaded or played. `<img>` and `<audio>` behavior
remains native. Optional `site.email` and
`site.phone` configuration values add contact links to the header; omit them
to keep contact details private. Optional social handles in `[site.social]`
add labeled social links below the header on the index and submission pages;
the Website field accepts a full HTTPS URL. Existing full HTTPS profile URLs
remain supported for compatibility.

## Folio editor

The local browser app is an authoring layer over the post records and media
registry, not a second HTML generator. It:

- creates post metadata and ordered typed subitems;
- imports supported media and allocates IDs without reuse;
- provides keyboard-accessible controls and sanitized rich-text paste;
- converts BMP, TIFF, HEIC/HEIF, and AVIF images to WebP; and
- invokes the existing validation/build path and previews drafts in the
  separate `.author-preview/` directory; deployable output in `build/` remains
  published-only.

Run it with `.venv/bin/folio`; it binds to loopback only.

Posts remain grouped by date in the index. Separate generated long-form pages
can be considered later if actual content volume requires them; use stable
ISO-date paths rather than two-digit-year filenames. Keep the deployed file
count comfortably below the account's limit, including generated pages,
stylesheets, and other static files.

## Testing

The `unittest` suite verifies parsing and validation, HTML escaping, media
manifest checks, ordered item rendering, media copying, generated archive
pages, draft-inclusive local previews, YouTube URL validation, workspace
persistence, reproducible builds, image normalization, and the local authoring
routes.
The project requires Python 3.12+, Flask, Jinja2, Markdown, Pillow,
pillow-heif, and PyYAML.
