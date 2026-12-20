# Folio: guidance for coding agents

## Start here

Read `ROADMAP.md` and the relevant code before making changes. Inspect
existing project instructions, documentation, tests, the current branch, and
working-tree state. Treat the roadmap as the source for priorities and
release gates; update it when evidence materially changes their status.

Work on one coherent improvement at a time. Preserve existing behavior and
project data unless the task calls for a change. Distinguish implemented
behavior, automated verification, and graphical or service checks that still
need user review.

## Product direction

Folio is a local-first tool for creating and publishing static sites. A user
should be able to open a site folder, write and arrange posts, preview the
result, and build a deployable site from the Ubuntu desktop without needing a
terminal.

The site project is the durable source of truth. Posts, media, settings, and
history should remain understandable and usable without Folio. Preserve
project data when upgrading or removing the application.

Local writing, saving, previewing, and building must work without a Cloudflare
account or Wrangler. Hosted features are optional and have separate
verification gates.

## Architecture

Maintain one shared authoring experience:

- The browser editor provides the authoring interface.
- The GTK desktop application provides the window, project selection, and
  lifecycle of the local server hosting that interface.
- The CLI and editor use the same authoring and build core.

The default desktop application hosts the editor in WebKitGTK. Improve this
experience through the shared editor and its desktop integration. Keep the
experimental native GTK editor separate; change it only when a task
specifically calls for it.

Keep the authoring server bound to loopback. Start and stop it reliably with
the desktop application, and show understandable startup and port errors.

## Desktop and authoring experience

Design the WebKit-hosted desktop interface as a cohesive writing and site
management workspace. Keep navigation clear, give writing room, and preserve
the existing browser layout for ordinary browser visits.

The Posts workspace should support editing multiple posts in a chronological
stream. Users should be able to edit posts in place without opening each one
as a separate page. Load older posts incrementally as the user scrolls.
Present each post in a format that relates clearly to the generated-site
preview. Keep draft or published state, save state, and post actions clear.
Loading more posts or navigating within the workspace must not discard another
post's unsaved edits, focus, or scroll position.

Provide clear project navigation and an obvious New post action. Open the
Posts workspace by default rather than opening a blank new post. A new post
starts without a content item; users add the item types they need. Provide a
clear way to close the selected post or return to the Posts workspace.

Put generated-site preview on its own destination with a clearly labeled,
easy-to-find navigation control. Keep draft-inclusive preview distinct from
the exact published output. Keep local build distinct from post publication
and Cloudflare deployment.

Keep secondary post options from crowding the writing area. Where the
interface uses a right-side options rail, provide a labeled, keyboard
accessible minimize and restore control. Preserve entered values when the
rail is collapsed. Put site-wide build and deployment controls in an
appropriate Preview or Build destination rather than mixing them with
per-post controls.

Support opening and switching projects, clear empty/loading/error states, and
small window sizes. Keep sidebar and destination navigation consistent across
the workspace.

## Keyboard, accessibility, and window behavior

Treat keyboard use as a complete workflow. Provide meaningful focus order,
visible focus, accessible names, and keyboard operation for navigation,
editing, menus, dialogs, and actions. Add or improve a conventional menubar
and command structure when the task or roadmap calls for it. Use clear
labels and document visible keyboard shortcuts; follow Ubuntu conventions
for menu and shortcut keys.

Check resizing, high-DPI behavior, and screen-reader labels for changed
interfaces. Preserve and restore the window's maximized state and dimensions
across sessions. Avoid relying on window-position restoration where the
display system does not support it reliably.

## Editing and media

Ordinary Text items use Markdown. HTML code items render sanitized source
markup. Preserve supported formatting when pasting from office and
note-taking applications, sanitize pasted markup, and retain a reliable
plain-text fallback.

Support existing text, gallery, audio, document, and YouTube items. New posts
should not begin with an unnecessary Text item. Audio labels are optional.
Selecting multiple MP3 files should create one audio item per file, with an
optional label for each. When one audio player starts, pause any other player
on that page, including players loaded later.

A user should be able to add more images to an existing gallery through
successive file selections. Preserve the gallery item and its current images
when another selection is added.

Use understandable progress and error messages for uploads, image
normalization, builds, and hosted operations. Report upload percentage when
measurable and processing phases when it is not.

## Site settings and generated output

Store site settings with the project as intended by the existing format.
Preserve compatibility with existing projects and settings.

Website fields accept full HTTPS URLs. Social profile fields should accept
user-friendly `@handle` values and construct platform URLs for supported
services. Continue to read recognized full profile URLs already stored in
`config.toml`. Validate values before saving.

Render configured identity and social links consistently in generated pages
and previews. Keep the site header readable at narrow widths. Do not add
profile links or other site content when the corresponding setting is empty.

When changing generated output, verify both draft preview and published
build behavior. Drafts must remain excluded from published output until the
post is marked published.

## Saving, publishing, and destructive actions

Make save state clear and protect users from losing unsaved work when
navigating, switching projects, or closing the application. Saving, previewing,
building, marking a post published, and deploying are distinct actions and
should be labeled accordingly.

Publishing to Cloudflare Pages requires a separate, explicit, confirmed
action. Keep credentials out of site projects and logs. Keep submission data
out of diagnostic output.

Do not silently alter published output, project content, or user data. Explain
the consequence and offer recovery before destructive operations, including
revision restore, media repair, and submission deletion.

## Data and file handling

Keep application preferences in the appropriate XDG location. Do not depend
on a writable installed application directory.

Handle missing, moved, unreadable, or read-only project folders with clear
errors and practical recovery options. Support paths with spaces and
non-ASCII characters.

Preserve compatibility with existing projects and revisions. When a format
change is necessary, provide a deliberate migration or compatibility strategy
and document its consequences.

## Hosted features

Cloudflare Pages publishing and the optional submissions service have their
own verification gates. They must not block local authoring and building.

Do not claim a hosted workflow is verified solely because a mock or local test
passes. Verify Pages and D1 against real, isolated resources before claiming
those workflows work. Keep credentials out of project content and logs.

Make submissions export and deliberate deletion explicit. Document retention
behavior and require confirmation before deletion.

## Packaging and release

The first release target described in the roadmap is an amd64 `.deb` for
Ubuntu 26.04 LTS. Keep the CLI, browser editor, and desktop shell usable in
the installed package without a source checkout or virtual environment.

The desktop launcher uses Ubuntu's GTK 4, libadwaita, WebKitGTK 6, and
PyGObject system packages. Do not copy `gi` into Folio or install PyGObject
with pip. Ensure the interpreter used by the desktop launcher can import
the system bindings. Preserve users' existing virtual environments and site
projects during setup and evaluation.

Resolve installed templates and assets from their packaged locations. Audit
runtime dependencies and avoid requiring write access to installed
application files. Treat graphical installation, real package upgrades,
removal and purge, and hosted-service workflows as separate checks.

Do not treat a source launch or package smoke test as proof that the installed
graphical application works. State which package and source revision were
actually checked.

## Implementation and verification

Trace the affected workflow from the user interface through the server to
the shared core before editing. Follow existing conventions where they support
the project direction. Avoid unrelated refactors and dependencies without a
clear need.

Run checks appropriate to the change, including relevant existing tests.
For desktop changes, exercise the actual WebKit-hosted interface when a
graphical environment is available. Automated tests and successful startup
do not count as visual verification. For save or build changes, verify that
content can be saved, reopened, and built without loss.

For settings or project-format changes, check compatibility with existing
configurations. For media changes, check the generated preview and published
output. For hosted changes, report whether tests used real services or
isolated substitutes.

If a required environment, dependency, or external service is unavailable,
state what was verified and what remains unverified. Do not overstate a
check's coverage.

In the final report, describe the user-visible change, why it was made,
checks performed, and material limitations. Keep the report concise and
identify any action that still needs the user's visual review.