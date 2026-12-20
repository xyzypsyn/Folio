# Folio Roadmap

## Product direction

Folio is a local-first tool for authoring a static site: writing and arranging
posts, importing media, previewing the result, and eventually publishing it.
The browser app is an interface to a site project, not the place where the
project's only copy of its content lives.

The deployment boundary stays explicit:

- The configured published-output directory (default `build/`) contains the
  site that is deployed.
- `.author-preview/` is a local preview that can include drafts.
- YouTube videos are embedded from YouTube; uploads and visibility settings
  remain in the account owner's control.
- The per-file deployment limit is 26,214,400 bytes (25 MiB), matching Pages.

## Current working model

Folio can create posts with optional titles, UTC timestamps, ordered text,
gallery, MP3, document, and YouTube items. It imports supported images,
preserves media IDs through the manifest, sanitizes pasted HTML, builds the
published site, and provides a separate draft-inclusive preview. The `folio`
command launches it from a Folio-compatible checkout.

The current working tree provides persistent recent-project selection through
the CLI, a searchable browser post library with editing and revision restore,
stale-edit detection, structured CLI export/edit/create workflows, and a
non-destructive media audit. Saving in the browser builds the published site
and refreshes the local preview. The explicit Wrangler deployment flow is
available through the browser and CLI when `[deploy]` is configured and
Wrangler is authenticated. The terminal menu is the default when `folio`
runs without a command; `folio --gui` opens the browser. New, empty site
folders can be initialized from the program checkout, and the browser Settings
page saves the output path and Wrangler Pages target into the project's
`config.toml`. This branch also contains a draft GTK editor and desktop
launcher for the prototype Ubuntu package.

## Priority 1: Finish project setup and persistence

The terminal can initialize a new empty site folder, select an existing one,
and remember recent paths. Remaining work:

1. Make the recent-project selector re-accessible from the browser app, not
   only the terminal menu and `folio --setup`.
2. Keep site configuration in the project's `config.toml`; keep app-level
   preferences separately under the user's XDG configuration directory.
   The current working tree uses a versioned `state.json` for recent paths.

The term for settings that survive closing and reopening the app is
**persistent settings** or **persisted state**. A database is not needed for
this. Posts and media already have suitable durable sources of truth:
structured post files, media files, and `content/media/manifest.json`.

## Priority 2: Finish the post library and editing

The browser post-library page lists, searches, filters, previews, edits, and
restores revisions for existing posts. CLI commands support listing, structured
record round trips, history, restore, and a media audit. Continue this
multi-page interface with:

- **Projects:** select, open, create, and switch the current site.
- **Posts:** retain browsing/search/filtering and expand history into a
  user-facing revision browser with clear diffs.
- **New/edit post:** open an existing post, revise it, reorder items, and save
  without changing its slug or accidentally reusing media IDs. Browser editing
  and structured CLI records now support this workflow.
- **Media:** extend the current audit into file previews and manifest ownership
  management.
- **Settings/help:** the browser Settings page now manages output and Pages
  deployment settings; continue explaining the full workflow.

Editing preserves the text-file source of truth and updates post files and
the media manifest safely. Successful edits retain a restorable post/manifest
snapshot in `.author-history/`; stale edits are rejected. Add confirmation and
recovery before offering permanent deletion. Keep each page keyboard-usable
and avoid requiring a single-page-app framework.

## Priority 3: Safe authoring and preview

- Keep draft-inclusive preview separate from deployable `build/`; identify
  drafts clearly and make the distinction hard to miss.
- Preserve the current atomic save/build behavior; improve error messages and
  prevent losing unsaved form work when navigating away or switching projects.
- Extend the current revision restore into diff/preview support before
  implementing destructive delete operations.
- Keep publishing explicit. Previewing or saving must never deploy to Pages;
  the Wrangler action must remain a deliberate, confirmed operation.

## Priority 4: Verify the working model

- Test the GUI in a real supported browser with keyboard-only navigation and a
  screen reader; do not claim accessibility certification without that audit.
- Test YouTube playback with an actual unlisted video whose owner permits
  embedding. `youtube-nocookie.com` is privacy-enhanced mode, not a guarantee of
  zero third-party requests or cookies.
- Test real MP3 playback and image conversion inputs, including rejection of
  oversized and unsupported files.
- Exercise interrupted saves, invalid manifests, duplicate slugs, moved or
  missing project folders, and preview/build failures.

## In progress: Ubuntu package

Prepare the `.deb` on `dev/ubuntu-deb`, with Ubuntu 26.04 LTS as the initial
target. See [the package preparation notes](packaging/ubuntu/README.md).
Package the application and launcher, not a user's site content. The package
depends on Priority 1: it must open a writable project folder rather than
trying to write into system-installed application files. Test installation,
upgrade, removal, and a clean first launch on the target Ubuntu release.

The public app name and future desktop launcher label are **Folio**; the CLI command is `folio`.
The browser editor remains available. The Ubuntu package is being developed
with a native GTK 4 and libadwaita editor using the shared Python core. It
does not embed the browser editor.
`generator.py` remains a compatibility entry point. The Python distribution
uses the name `folio-flat-file`. The GitHub repository name remains unchanged.

## Priority 5: Verify optional Pages deployment

The opt-in Wrangler flow is implemented. Verify it against a real Direct Upload
Pages project, including production-branch configuration, missing credentials,
failed uploads, and successful deployment. Keep local-only authoring fully
usable without Cloudflare credentials or Wrangler installed.

## Release blockers and checks

These checks are ordered by what would block a usable Ubuntu release:

1. **Native workflow:** finish the GTK editor for galleries, audio, documents,
   YouTube items, post revisions, media inspection, site settings, and the
   submissions inbox. Preserve unsaved edits when switching posts or projects.
   Keep deployment confirmed and show its progress and failure clearly.
2. **Real package installation:** install the `.deb` on a clean Ubuntu 26.04
   machine using apt. Verify the launcher, CLI, first site creation, editing,
   preview, and system Python imports without the source checkout or a virtual
   environment. Then test upgrade and removal with an existing user project;
   its posts, media, config, and history must remain untouched.
3. **Package maintenance:** choose a private Python package name, add copyright
   and license metadata, define package versioning and upgrade rules, and
   check that the archive contains no site content, credentials, or build
   caches. Record a repeatable release build and checksum. Keep HEIC support
   tested through Ubuntu's decoder packages; decide whether DNG remains an
   optional format or gains a packaged decoder.
4. **Cloudflare operations:** test Pages creation and deployment with a real
   account, including an assigned `pages.dev` address and a failed upload.
   Test D1 schema setup, Pages binding, secret configuration, a real visitor
   submission, throttling, and reading it in the local inbox. Add a deliberate
   way to export and delete submissions, with a documented retention choice.
5. **Recovery and accessibility:** test interrupted saves and builds, stale
   edits, missing folders, and restore from a copy of a site project. Exercise
   the native editor with keyboard navigation and a screen reader before
   describing it as accessible.
