# Folio master roadmap

Updated 2026-12-20 for `dev/ubuntu-deb`. This is the working plan for the
native Ubuntu release. [The package notes](packaging/ubuntu/README.md) record
build commands and environment checks; this file sets product priorities and
release gates.

## Destination

Folio should let someone open a site folder, write and arrange a complete post,
preview it, and produce a deployable static site from an Ubuntu desktop without
opening a terminal. The project folder is the durable source of truth: posts,
media, settings, and history remain readable and usable without Folio. The GTK
app, browser editor, and CLI should use the same authoring and build core.

The first release target is an amd64 `.deb` for Ubuntu 26.04 LTS that can build
and preview a real site. Cloudflare Pages publishing and the optional
submissions service have separate service verification gates. Local writing and
building must work without a Cloudflare account, network connection, or
Wrangler installation.

### Product choices from development and hands-on use

- The main post window should show the ordered items themselves, including
  editable text, image previews, YouTube previews or links, audio controls,
  and document names and actions. Fold the useful parts of **Manage items**
  into this view; keep a separate dialog only for tasks that need more space.
- Make writing simple and spacious. Ordinary Text items use Markdown and show
  typed HTML tags literally on the site. A separate **HTML code** item renders
  sanitized source markup. This choice is now available in both GTK and the
  browser editor. Pasting formatted text from LibreOffice should
  preserve supported formatting without requiring an author to write HTML.
  A large formatting toolbar is not the primary writing flow.
- Keep post and site actions grouped by purpose. Fields must resize with the
  window and remain visible at its right edge. A clean, restrained GTK layout
  is preferable to adding controls merely because they exist.
- New post slugs default to a readable title followed by a UTC date and time.
  An author can still edit a slug before saving.
- Play audio inside Folio with a visible seek timeline and stop playback when
  its view closes. Preview a site through a loopback HTTP server so embeds,
  including YouTube, work as they will on a hosted site.
- Saving and previewing are local operations. Publishing to Pages requires a
  separate, confirmed action. A preview that includes drafts must be clearly
  distinguished from the published build.
- The optional submission form uses the built `submit.html`, a Cloudflare
  Pages Function, and D1. GTK should configure it and read submissions through
  the existing Wrangler integration without storing Cloudflare credentials in
  the site project.

## What exists on this branch

The shared core supports text, gallery, audio, document, and YouTube items;
media IDs and manifests; post revisions; sanitized HTML; published builds;
draft-inclusive preview; and explicit Pages deployment. The browser editor
and CLI remain available. The GTK editor can open/create projects, search
posts, edit metadata and text, add media and YouTube items, reorder and remove
items, edit item details, view and restore revisions, build, preview, and
confirm deployment. Mixed-post items now appear as cards in the main editor
with image previews, inline audio controls, document and YouTube actions, and
reorder/remove controls. Text and HTML source items, titles, and document
descriptions are edited on those cards; the separate **Manage items** dialog
has been removed. Image alt-text editing is paused by request; existing saved
alt values remain in post data and rendering.
It has a site settings dialog and a read-only, paged D1
submissions inbox. Plain GTK text posts are saved as text; the explicit HTML
code item stays editable as source in GTK and the browser editor. Rich HTML
paste inserts at the cursor or replaces the selection without clearing
surrounding text; emphasis and safe link destinations survive editing. List
structure now has an editable marker representation and serializes back to
ordered or unordered HTML lists; confirm the complete GTK save/reopen/build
round trip during the desktop walkthrough.
An inline audio player with a seek timeline is present. GTK published builds
and preview builds now run in a worker thread; saves, deployment, project
switching, and close are held until the build completes. Post and Site actions
are pinned above the scrolling editor. Gallery previews decode through Pillow,
including WebP files that GTK's direct loader may not display. The GTK header now
lists recent projects from the existing XDG state file and routes switches
through the unsaved-change prompt. The post sidebar now displays 100 rows at
a time, searches across all posts, and can reveal later matches on demand.

A prototype `.deb` builds and passes an extracted-package smoke check. An
Ubuntu 26.04.1 Server Multipass instance has passed apt installation, CLI
site creation/build, a synthetic-version upgrade, and removal/purge checks
that preserved the site project. A YouTube embed worked in a laptop loopback
preview. These results do not cover a clean graphical Ubuntu install, a real
older-package upgrade, end-to-end Cloudflare service use, or the complete
native authoring workflow. The package remains a prototype.

## Execution order

Each work block should finish with a visible user workflow and a short note
about what was actually verified. Fix data-loss and build failures before
adding optional features. Keep the branch and this roadmap current as slices
land.

### 1. Make the core post workflow trustworthy

**Next implementation block.** Work on this before expanding the settings or
submissions UI: it is the path the user needs to build a real site.

1. Complete the ordered item view now in the main window. Text and HTML source
   items, titles, and document descriptions can be edited there. Refine text
   paste and editing so it feels like one post editor. Keep reordering and
   removal clear and reversible before save. Revisit image alt-text controls
   only after deciding how they should fit the authoring flow.
2. Finish the text round trip: type literal HTML into Text, paste formatted
   content from LibreOffice, add HTML code, save, reopen, edit, save again,
   build, and inspect output. Check paragraphs, emphasis, headings, links, and
   ordered/unordered lists. Keep pasted formatting where supported and keep
   HTML source available for HTML code items.
3. Complete import feedback: show progress and useful errors for unsupported,
   oversized, missing, or conversion-failed media. GTK checks selected formats
   and source sizes before queueing, and reports totals and skipped files.
   HEIC/HEIF photos are converted to temporary WebP files when selected, then
   imported into the site on save. Verify this path with both `pillow-heif` and
   the Ubuntu `heif-convert` fallback; add visible progress during conversion
   if it takes noticeable time. Verify optional DNG conversion on the release
   system.
4. Finish the usability pass: confirm item order, IDs, and metadata survive
   edits; handle save failures, stale revisions and duplicate slugs clearly;
   revisit window scaling and focus on the laptop. Most navigation paths
   already have Save/Discard/Cancel prompts; verify each path and close flow.

**Done when:** a user can create and revise a mixed-media post entirely in
GTK, reopen it with the same text, formatting, order, IDs, and metadata, and
build a correct published page. A draft stays out of the published build.

### Completion estimate and calendar shape

These are planning ranges, not measured completion scores. They assume roughly
8–12 focused development hours per week and timely access to a graphical Ubuntu
26.04 machine. The user can facilitate Ubuntu laptop testing later and has a
Cloudflare account already working with Pages and Workers. Schedule those
hands-on checks as a release milestone; use an isolated Pages project and D1
database for test submissions rather than production site data.

- **Local authoring and build `.deb`: about 60% complete.** Core features are
  broad, and server-side package lifecycle checks pass. The largest remaining
  risks are the integrated GTK content round trip, failure recovery, package
  metadata/runtime audit, and clean graphical install.
- **First usable local release: about 3–6 weeks.** Finish the GTK walkthrough
  and fixes (roughly 1–2 weeks), package hardening and clean graphical install
  (1–2 weeks), then recovery/accessibility and release documentation (1–2
  weeks). Work can overlap where it does not hide content or packaging bugs.
- **Pages and submissions service claims: about 1–3 additional weeks after
  local release qualification.** This includes real Pages deployment, visitor
  submissions and inbox reading, then safe export/deletion and a documented
  retention choice. The existing Cloudflare account removes initial account
  setup from the schedule; allow extra time only if integration issues appear.
- **Overall product toward the full stated destination: about 50–55%.** This
  weights the local release as the main goal and includes Cloudflare,
  accessibility, recovery, and post-release maintainability. Re-estimate after
  the end-to-end GTK workflow and clean graphical install pass.

### 2. Complete the everyday site workflow

1. The GTK recent-project switcher is present. Add clear recovery for missing,
   moved, or read-only site folders. Keep site configuration in `config.toml`
   and application preferences in XDG state. Ensure paths with spaces and
   non-ASCII names work.
2. Build and preview work no longer blocks the GTK event loop. Improve status
   presentation and show clearly which output is public and which includes
   drafts. Keep the preview server bound to loopback and stop it on exit.
3. Finish the revision experience with a readable before/after diff or
   preview, restore confirmation, and a documented history policy. Offer a
   recovery path before permanent deletion or media manifest repair.
4. Complete project settings and help around output folder, site identity,
   theme, Pages target, submission link, and D1 database. Check the GTK and
   browser editors read the same settings and give consistent results.
5. Extend the current media audit into a browsable view of ownership, missing
   files, and unreferenced files. Require confirmation and recovery for any
   destructive repair.

**Done when:** an ordinary user can move between projects, understand build
and draft state, recover a mistaken edit, and diagnose a missing asset without
using the CLI.

### 3. Finish optional hosted workflows

1. Verify Pages configuration and deployment with a real account: project
   creation or selection, production branch, `pages.dev` address, successful
   upload, failed upload, missing/expired Wrangler login, and no accidental
   deploy on save or preview.
2. Verify the Pages Function and D1 binding with a real visitor submission:
   schema setup, secret and binding names, validation, throttling, inbox
   reading, and errors when the service is unavailable. Keep credentials out
   of project content and logs.
3. Add explicit inbox export and deliberate deletion. Document the retention
   choice and what data remains in D1 after an export. Make deletion require a
   clear confirmation and show the affected records.

**Done when:** the hosted claims have been exercised against real Pages and D1
resources. Until then, describe them as available integrations awaiting
service verification; they are not a blocker for local site building.

### 4. Harden the Ubuntu package

1. Give the Python modules a private package identity or prove the current
   `src` layout cannot collide with another installed module. Confirm every
   template, static asset, and Function loads from installed paths without the
   source checkout or a writable `/usr/share/folio`.
2. Choose and record the project license and copyright holders, then add
   Debian copyright metadata. Define versioning, config compatibility, and
   upgrade/downgrade expectations. Keep the `folio` command, app name,
   desktop file, icon, and help consistent.
3. Audit Ubuntu 26.04 dependencies and supported formats using system Python
   and installed GTK, libadwaita, GStreamer, and HEIC packages. State optional
   format support precisely. Keep the browser editor and CLI usable alongside
   GTK.
4. Make the package build repeatable from a clean tree. Inspect the archive
   and maintainer scripts for credentials, projects, caches, development
   files, and network side effects. Record build inputs and SHA-256 checksum.
5. Install the actual `.deb` on a fresh graphical Ubuntu 26.04 amd64 system as
   a normal user. Launch from the app menu and terminal, create/open a site,
   edit a mixed post, build and preview. Upgrade from a prior real package
   version; remove and purge with site data and history intact. The Server VM
   check remains useful for CLI and lifecycle regression work.

**Done when:** the installed package completes the core workflow without a
checkout, virtual environment, or administrative access to the project. The
package archive contains application files only.

### 5. Qualify and publish the first usable release

- Run the meaningful shared-core checks and a hands-on GTK walkthrough of
  mixed posts, imports, build, preview, revisions, settings, and errors.
- Exercise interrupted saves/builds, invalid config and manifest, duplicate
  slugs, low disk space, missing media, and a copied project opened on another
  machine. Confirm user content survives package removal and upgrades.
- Check keyboard use, focus order, labels, resizing, high DPI, and a screen
  reader in GTK. Review the browser editor separately; record known limits.
- Confirm MP3 playback and an owner-authorized unlisted YouTube embed on a
  real desktop. Note that YouTube embeds can contact YouTube services.
- Publish install and upgrade instructions, supported Ubuntu version and
  architecture, checksum, supported formats, backup guidance, and known
  limitations. Update README, User Guide, and package notes to match the
  released behavior. Keep the source branch and release artifact traceable.

**Release gate:** call the `.deb` usable for local site building only after a
fresh graphical install completes the full authoring/build/preview workflow
and an upgrade/removal check preserves an existing project. Make hosted
publishing and submissions claims after their separate real-service gate.

## After the first release

Use real author feedback to prioritize improvements: templates and site
appearance, more faithful office-document paste, richer media inspection,
project portability and backups, and submissions management. Maintain the
browser editor and CLI through the native transition; retire or narrow an
interface only after its users have an equivalent documented path. Track
measured usability problems and release failures here rather than assigning a
speculative completion percentage.
