# FOLIO

Folio stands for Flat-file Object Log & Index Output.

Folio is a local-first tool for writing posts and building a static website.
It provides a command-line interface and a browser editor that runs on your
computer. Your site project stores its settings, posts, media, and generated
site separately from the program checkout.

Folio builds a static `index.html` and the assets it needs. Drafts stay out of
the published build; a separate local preview can include them. Builds do not
deploy or upload anything. Optional Cloudflare Pages deployment uses Wrangler
and requires an explicit action.

## Quick start

Python 3.12 or newer is required. From a checkout of this repository:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
.venv/bin/folio setup
.venv/bin/folio
```

Setup lets you choose or create a site project. The `folio` command opens a
terminal menu; choose **Open browser editor** to start the local editor at
<http://127.0.0.1:8765/>. Keep the terminal running while editing. The Ubuntu
desktop app opens that same editor in its own WebKitGTK window. You can start
the desktop app directly with:

```bash
.venv/bin/folio desktop
```

The former native GTK editor remains available as an experimental option with
`.venv/bin/folio desktop --experimental-gtk`.

In the editor, create posts, add text or media, and save. Keep posts as drafts
while working; publish them when they should appear on the public site. Use
**Build published site** to generate the site. See [QUICKSTART.md](QUICKSTART.md)
for the guided setup.

## Site projects

A site project is independent of this program checkout. It contains
`config.toml`, `content/posts/`, `content/media/`, `templates/`, `static/`, and
the generated output directory (by default `build/`). Keep personal site
projects outside the program repository if you do not want their source files
included in program Git operations.

Pass a project directory explicitly when running commands outside its
directory:

```bash
.venv/bin/folio --project-dir /path/to/site build
.venv/bin/folio --project-dir /path/to/site list
.venv/bin/folio --project-dir /path/to/site media-audit
```

The project directory can also be selected through `folio setup`. Folio
remembers the selected project for later use.

## License

Folio's program code and included program assets are licensed under the
Zero-Clause BSD License (0BSD). See [LICENSE](LICENSE). Uploaded site content
and other project files remain the property and responsibility of their
respective owners; this license does not relicense them. Third-party
components retain their own licenses, which are documented with the relevant
distribution when bundled.

## Posts and media

Posts are UTF-8 text files with YAML front matter and ordered content items.
The editor supports text, image galleries, audio, documents, and YouTube
embeds. Text supports Markdown. Draft posts are available in the local editor
preview and are excluded from the published build.

Folio assigns media filenames and IDs, tracks assets in
`content/media/manifest.json`, and checks media references during builds. The
`media-audit` command reports missing, unregistered, unreferenced, or
misassigned assets. Post revisions are saved in `.author-history/` and can be
reviewed or restored through the editor or CLI.

## CLI commands

```bash
.venv/bin/folio --help
.venv/bin/folio --project-dir /path/to/site build
.venv/bin/folio --project-dir /path/to/site preview
.venv/bin/folio --project-dir /path/to/site list
.venv/bin/folio --project-dir /path/to/site media-audit
```

Other commands include `add-post`, `export`, `edit`, `history`, `restore`,
`delete`, `clean`, `empty-site`, and `deploy`. Deletion and empty-site actions
require explicit confirmation. Deployment is supported for Cloudflare Pages
when Wrangler and the project settings are configured.

There is no separate `publish` or settings command. Change a post's `status`
through `export` and `edit`, then use `build` to update published output.
`deploy` builds posts already marked Published and uploads them; it does not
change post statuses. RSS can be enabled by setting `rss_enabled = true` in
the project's `[site]` section in `config.toml`.

## Guides

- [Quickstart](QUICKSTART.md): install Folio and make your first site.
- [User Guide](USER_GUIDE.md): project setup, editing, media, CLI, builds,
  deployment, updates, and backups.
- [Specification](SPECIFICATION.md): supported content and behavior details.
- [Roadmap](ROADMAP.md): planned work.
