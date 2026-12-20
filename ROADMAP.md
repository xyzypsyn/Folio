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

The native GTK editor and prototype `.deb` are being developed on
`dev/ubuntu-deb`, targeting **amd64 Ubuntu 26.04.1 LTS** first. See
[the package preparation notes](packaging/ubuntu/README.md).
Package the application and launcher, not a user's site content. The package
depends on Priority 1: it must open a writable project folder rather than
trying to write into system-installed application files. Test installation,
upgrade, removal, and a clean first launch on the target Ubuntu release.

The public app name and future desktop launcher label are **Folio**; the CLI command is `folio`.
The browser editor remains available. The development branch has a GTK text
editor, desktop launcher, and package builder; the installed package and full
native workflow have not been verified yet. The GTK app uses the shared Python
core and does not embed the browser editor.
`generator.py` remains a compatibility entry point. The Python distribution
uses the name `folio-flat-file`. The GitHub repository name remains unchanged.

## Ubuntu release plan

Track these as release work, not as evidence that the current prototype has
already completed them. The target is Ubuntu 26.04 LTS amd64. Keep the browser
editor and CLI available during the native transition.

### Branch progress (2026-12-19)

Completed on `dev/ubuntu-deb`: package build and archive checks; Ubuntu Server
26.04 install, CLI/site build, synthetic upgrade, and project-preserving remove
and purge checks; GTK project selection, text-post create/edit, build/preview,
unsaved-change prompts, readable mixed-post display, metadata editing, YouTube
append, revision list/restore, and searchable post list. These checks do not
include a graphical-session install test or upgrade from an actually released
older package.

Current implementation slice: media import and item management for galleries,
audio, documents, and YouTube in new or existing posts. GTK can reorder and
remove items, edit item titles, gallery alt text, and document descriptions;
the main editor handles single-text posts and text rows in mixed posts. The GTK
text field accepts sanitized `text/html` clipboard paste and falls back to
plain text, and saved HTML text items load back with inline formatting;
the Add item menu also accepts a titled HTML content block for pasted or typed
source, and text rows in mixed posts now have an edit action. HTML is sanitized
before rendering without a large formatting toolbar. Loopback preview playback
of a YouTube video was manually confirmed
on the laptop after changing from a `file://` preview to local HTTP. The GTK app
now has a read-only Submissions inbox backed by the existing remote D1/Wrangler
reader; it loads asynchronously, supports newer/older pages, and displays setup
or authentication errors. Export, deletion, retention controls, and a real
authenticated D1 session remain to be implemented and verified. GTK now also
has a Site settings dialog for site title, contact details, output directory,
theme, submission link and D1 name, and Pages target. The submission link
controls the existing build's submit page link; the page and bundled Pages
Function are produced by the shared builder. The app still needs real
Wrangler/D1/Pages verification. The `.deb` was rebuilt and its out-of-tree
launcher/site-creation/build smoke check passed for this slice. Next: add
media import feedback and thumbnail previews, then continue package metadata,
dependency, graphical install, and real service checks. Revisit GUI layout on
the laptop as changes land. Estimated release readiness is roughly 50%:
package/lifecycle checks are substantially further along than native feature
coverage. Reassess this estimate as release gates pass.

### Development work blocks

Use these as the implementation sequence on `dev/ubuntu-deb`. Each block
should land as a reviewable change with focused coverage for its shared-core
behavior. Do not start a later block if it depends on an unresolved data-loss
or packaging issue from an earlier one.

1. **Protect edits and project transitions.** Implement dirty-state tracking,
   Save/Discard/Cancel prompts for every navigation path, failed-save
   retention, stale-edit recovery, and close-window handling. Acceptance:
   no post or project switch can silently discard a user's work.
2. **Stabilize the desktop foundation.** Keep builds/deploys responsive, add
   robust project selection and recent projects, preserve list selection,
   improve status/error presentation, and handle missing/read-only paths.
   Acceptance: first launch, open, create, save, build, and preview work from
   ordinary user-owned folders without blocking the interface.
3. **Add structured post items.** Build an item editor for text, gallery,
   audio, document, and YouTube records, with ordering and validation.
   Acceptance: round-trip a mixed-item post without changing slug, order,
   timestamps, or media IDs unexpectedly.
4. **Add media workflow.** Import files, show conversion and size feedback,
   browse media and usage, identify missing/orphaned entries, and provide
   recoverable manifest repairs. Acceptance: supported import cases work and
   destructive media changes are confirmed and recoverable.
5. **Finish revision and settings workflows.** History and restore are
   available; GTK now edits site identity, output, theme, submission, and Pages
   settings. Add diffs and preview before restore. Acceptance: stale revisions
   cannot overwrite current work and settings persist in the project config.
6. **Finish submissions workflow.** The GTK inbox is in place for paged,
   read-only viewing through Wrangler and the project's configured D1 database.
   Add export and deliberate deletion with a documented retention policy.
   Acceptance: setup and credential errors are clear, and no secret appears in
   logs or project content; verify against a real authenticated D1 project.
7. **Harden and inspect the package.** Resolve resource paths and module
   identity, add metadata, audit dependencies and archive contents, then
   produce a repeatable build and checksum. Acceptance: package runs from its
   installed paths and contains application files only.
8. **Run release qualification.** Install, exercise, upgrade, remove, and
   verify project preservation on clean Ubuntu 26.04 amd64; run recovery,
   accessibility, media, and real service checks. Acceptance: publish the
   tested environment, results, supported formats, and known limitations.

### 1. Make the native editor safe to use

- Add a dirty-edit state covering title, slug, summary, text, and publish
  status. Before changing post, creating a post, opening/creating a project,
  or closing the window, offer **Save**, **Discard**, and **Cancel**. A failed
  save must keep the editor open with its content intact.
- Preserve the selected post and useful focus/selection after saving or
  refreshing the library. Report stale-edit conflicts and offer reload or
  copy-out recovery without silently overwriting newer content.
- Keep slow builds and deployment work off the GTK main loop. Disable only
  conflicting actions, show progress, and surface actionable failure details.
- Make project path and recent-project handling usable from the window. Handle
  moved, deleted, inaccessible, and read-only project folders with recovery
  choices rather than unhandled exceptions.
- Confirm before any action that can replace existing project files. Never
  create site content under the system-installed application directory.

### 2. Complete the native authoring workflow

- Support ordered text, gallery, MP3, document, and YouTube items, including
  adding, editing, removing, and reordering items while preserving media IDs.
- Provide media import with supported-format and size feedback, image
  conversion status, duplicate handling, and clear optional-format messaging
  for HEIC/HEIF and DNG.
- Add a media browser with thumbnails/previews, dimensions and file details,
  ownership/use information, missing-file detection, and safe manifest repair.
  Do not delete files or media records without confirmation and a recovery path.
- Add revision history with readable diffs or before/after previews, restore
  confirmation, stale-edit protection, and clear history retention behavior.
- Add project settings for output path and Pages target, plus access to site
  identity/theme settings where supported by the shared core.
- Add submissions inbox access with explicit export and deletion actions and
  documented retention behavior. Keep credentials out of project files and
  logs; make missing D1/Pages setup understandable.
- Keep keyboard navigation, labels, focus order, shortcut behavior, and
  scalable layouts in the design. Verify with a screen reader before making
  accessibility claims.

### 3. Harden the package and release process

- Separate installed program resources from mutable site content and verify
  every resource lookup works from `/usr/share/folio`, without a checkout,
  virtual environment, or writable install directory.
- Resolve the shared `src` module naming collision before wider system Python
  installation, or otherwise prove it cannot shadow unrelated modules.
- Add copyright/license metadata and packaging policy, choose a private
  distribution/module identity, document versioning and configuration
  compatibility, and define upgrade/downgrade expectations.
- Audit declared Debian dependencies against Ubuntu 26.04 packages and Python
  3.14. Verify GTK/libadwaita, HEIC decoder packages, and any optional DNG
  decoder. State exactly which image formats work without optional packages.
- Build reproducibly from a clean source tree. Inspect package file list and
  maintainer scripts for site content, credentials, caches, writable paths,
  and unintended network activity. Record archive checksum and build inputs.
- Verify desktop metadata, icon, launcher command, application ID, CLI help,
  and user-facing name are consistent. Check desktop launch from a clean user
  session and when no project has yet been selected.

### 4. Verify install, upgrade, and removal

- On a clean Ubuntu 26.04 amd64 system, install with apt and launch without
  the source checkout or a virtual environment. Check dependency resolution,
  system Python imports, `folio --help`, native launch, and CLI/browser mode.
- Create a new project in a user-owned location; open a copied existing
  project; create/edit each supported post item; import media; build published
  output; preview drafts separately; and confirm deployment remains explicit.
- Upgrade from the previous package version with an existing project. Check
  posts, media, manifest, config, revision history, submissions, and app state
  remain intact and readable. Check failure/rollback behavior if upgrade is
  interrupted.
- Remove and purge the package with a project present. User projects and
  content must remain untouched. Document what package removal does to
  application preferences and logs.
- Repeat the first-launch and core workflow as a non-admin user with ordinary
  permissions, and test paths with spaces and non-ASCII characters.

### 5. Verify site operations and recovery

- Exercise failure cases: invalid config/manifest, duplicate slugs, missing
  media, unsupported and oversized imports, low disk space, interrupted save,
  failed build, lost network, expired Wrangler credentials, and failed upload.
- Test restore from a copied site project and confirm the app does not require
  hidden machine-local state to open the project. Document backup and restore
  for projects and app preferences.
- With a real Pages account, verify Direct Upload creation, production branch,
  `pages.dev` address, missing credentials, successful deployment, and failed
  deployment. Keep credentials out of logs and project content.
- With a real D1 binding, test schema setup, secrets, visitor submission,
  throttling, inbox reading, export, deletion, and the documented retention
  policy. Confirm local authoring works with all Cloudflare features absent.
- Test real MP3 playback and an owner-authorized unlisted YouTube embed. Note
  that privacy-enhanced YouTube embedding can still contact YouTube services.
- Run browser and GTK keyboard/screen-reader audits on supported environments;
  record tested versions and known limitations without claiming certification.

### Release gates

Do not call the Ubuntu package a usable native release until the native editor
can complete the documented core workflow and clean install, upgrade, and
removal checks pass. Treat real Cloudflare account checks as a separate gate
for advertising hosted deployment or submissions support. Publish the tested
Ubuntu version, architecture, package checksum, supported formats, and known
limitations with each release.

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
