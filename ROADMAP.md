# Folio master roadmap

## Maintenance baseline — 2026-12-24

0.1.2 is the local daily-use baseline. Keep the existing feature set steady;
prioritize reproducible bugs, data preservation, and usability problems found
in ordinary use. The proposals below are a backlog, not a commitment to expand
the app. See [MAINTENANCE.md](MAINTENANCE.md) for verification and recovery.

Updated 2026-12-23 for `dev/ubuntu-deb`. The Ubuntu desktop app is a GTK shell
around Folio's existing browser editor. [The package notes](packaging/ubuntu/README.md)
record build commands and environment checks; this file sets product
priorities and release gates.

## Destination

Folio should let someone open a site folder, write and arrange a complete post,
preview it, and produce a deployable static site from an Ubuntu desktop without
opening a terminal. The project folder is the durable source of truth: posts,
media, settings, and history remain readable and usable without Folio. GTK
provides the app window and project entry point; the existing browser editor
provides the editing UI. The CLI and editor use the same authoring and build
core.

The first release target is an amd64 `.deb` for Ubuntu 26.04 LTS that can build
and preview a real site. Cloudflare Pages publishing and the optional
submissions service have separate service verification gates. Local writing
and building must work without a Cloudflare account or Wrangler installation.

## Product choices

- Maintain one authoring UI: the browser editor. The GTK app owns its window,
  project selection, and local server lifecycle; it must not grow a second set
  of post, media, settings, history, or submissions screens.
- Ordinary Text items use Markdown. A separate HTML code item renders
  sanitized source markup. Preserve supported formatting when pasting from
  office editors.
- Start new posts with no content item selected. Images-only, audio-only, and
  other non-text posts should not begin with an unnecessary Text item.
- The desktop sidebar should keep post browsing beside the composer and load
  older post headers incrementally as the user scrolls, so large projects do
  not require rendering every entry at once. Keep the active or newly created
  post visible at the top. Use the same progressive list pattern for visitor
  submissions when that service is available.
- New post slugs default to a readable title followed by a UTC date and time.
- Saving and previewing are local operations. Publishing to Pages requires a
  separate, confirmed action. Draft-inclusive previews must be clearly
  distinguished from the published build.
- Optional Submit, Contact, and Guestbook forms use separate generated pages,
  Cloudflare Pages Functions, and D1 databases. Contact and Submit are private;
  Guestbook posts are public. Keep credentials out of the site project.

## What exists on this branch

The shared core and browser editor support text, gallery, audio, document, and
YouTube items; media IDs and manifests; post revisions; sanitized HTML;
published builds; draft-inclusive preview; site settings; separate Submit,
Contact, and Guestbook forms and inboxes; and explicit Pages deployment. The
Settings page can check Wrangler and create or initialize each form's D1
schema. Pages bindings still require setup in Cloudflare; the new Contact
function and its real D1 path have not been service-qualified. The GTK launcher
owns project selection and the local server lifecycle, then opens the shared
editor with an explicit desktop presentation flag. That context provides a
project sidebar, searchable post list, destination navigation, and a wider
work area while ordinary browser visits retain the existing page layout.
Revisions remain attached to post editing; message inboxes stay destinations
because their workflows support reading and handling records. The 0.1.1
package has now been launched from the applications menu and exercised in a
graphical Ubuntu 26.04.1 amd64 VM. The remaining manual checks and the
distinction between the VM's XFCE/xrdp session and native GNOME are listed
below.

The previous native GTK post editor is preserved in
`src/desktop_gtk_experimental.py` and is available with
`folio desktop --experimental-gtk`. The default desktop command opens the
browser editor inside the GTK shell.

The 0.1.1 `.deb` passed a real apt upgrade from 0.1.0 in the separate Ubuntu
26.04.1 server VM, and the project and user state survived upgrade, removal,
and purge. The installed GTK/WebKitGTK application was separately reviewed in
the graphical Ubuntu VM. Cloudflare Pages and D1 remain separate service gates.

## Execution order

### Next tasks

The feature set is frozen for first-release stabilization. Work through the
ordered reliability gates below before considering promotion to `main`:

1. **Markdown saves — implemented and verified (2026-12-23).** The authoring
   API now accepts Markdown `text` and HTML `html` payloads while requiring
   exactly one representation. A regression test reproduces the former HTTP
   400, then verifies saved Markdown source and generated preview output. The
   full automated suite passes (117 tests). The separately prepared release
   plan and check script were not present in the checkout during this pass.
2. **Posts stream unsaved work — implementation and Chromium checks passed
   (2026-12-23).** Card insertion and post-save ordering now position only the
   new or saved card, so neighboring iframe editors stay attached. Optional
   Playwright coverage passes for New post, saving another post, Ctrl+S,
   loading more than eight posts, search, and collapse/reopen. Interactive GTK
   project-switch and close-cancel checks remain unverified.
3. **Successive and concurrent saves — implementation and checks passed
   (2026-12-23).** Saved uploads now reuse their server-assigned media IDs on
   later saves; gallery order, audio labels, and documents retain their
   references. A project advisory lock serializes create, update, delete,
   restore, and Clear site mutations across threads and local processes. Save
   responses return only media references, and edits made during a save remain
   dirty. Deterministic thread/process, stale-revision, media-audit, build,
   mixed-media Chromium, and WebKitGTK checks passed. The complete suite passed
   118 tests with 7 optional Playwright tests skipped; all 7 optional Chromium
   tests passed separately. The WebKitGTK check used the actual desktop editor
   endpoint in a disposable GTK window; full GTK shell lifecycle checks remain
   outside this step.
4. **Consistent, rollback-safe builds — implemented and verified
   (2026-12-23).** The builder checks that post source signatures stay stable
   during metadata and full-content reads, and keys cached pages to the
   captured revision. If a post changes between selection and rendering, the
   build stops before replacing the last output. Static files that collide
   with generated pages are rejected before they can write through a reused
   hard link. Controlled published-to-draft and cached-output collision checks
   pass. Eight builder tests cover failed rendering, copy fallback, draft-only
   media separation, cache reuse, and equality between a cached older-post
   update and a clean rebuild. The supplied build-failure regression passes.
5. **Clear site recovery and Deploy consequences — implemented and verified
   (2026-12-23).** Rollback now removes a replacement manifest only after
   Folio began writing it, restores only entries actually staged, and keeps
   recovery staging directories when restoration fails. Symlink refusal,
   manifest-staging failure, failed empty build, and failed restoration checks
   preserve or report posts, media, history, manifest, and prior output. A
   stubbed normal Deploy rebuild confirms that retained Published posts are
   uploaded after Clear site. Settings confirmation, CLI prompts and help, and
   the user guide explain that the empty index and message are temporary. No live
   Cloudflare request was made.
6. **Preview refresh and build status — implemented and verified
   (2026-12-23).** Browser Refresh now rebuilds the draft-inclusive preview
   through the existing local preview API, including newly added media.
   Published output selection displays the last built artifact or explains
   that Build is needed; it does not trigger a build. A single Build click
   sends one request, and request generations prevent a late preview response
   from replacing a newer mode. Freshness compares source times with the
   completed output directory, so rebuilding an older post no longer leaves a
   cached index falsely marked stale. Five new Preview & Build Chromium checks
   cover draft refresh, missing output, failed and rapid mode changes, empty
   output, and one-click builds; seven existing stream Chromium checks passed.
   The WebKitGTK Preview & Build page was opened and exercised in a disposable
   project. Quickstart and user-guide instructions now match these behaviors.
   Hosted deployment remains unverified.
7. **Desktop lifecycle and error recovery — implemented and behaviorally
   verified (2026-12-23).** `AuthoringServer` now owns its Flask app and stops
   its separately opened built-site preview server as well as its authoring
   port. Repeated stop and two-project switch checks confirm both loopback
   ports close. The GTK shell starts a replacement server before retiring the
   current WebView, keeps the current project usable if replacement startup
   fails, removes retired WebViews, and ignores late callbacks from them. The
   build worker reports template exceptions and completion restores Build for
   retry; the shell blocks window close while a build is running. Ten desktop
   unit tests passed, including real separate-preview port checks and a
   malformed-template build. A disposable GTK 4/WebKitGTK 6 interaction run
   exercised failed and successful switches, stale callbacks, close blocking,
   port closure and template-error recovery. The installed package was also
   exercised against a cloned project with an unwritable build output. A
   screenshot review confirmed the error dialog named the failed path; after
   restoring the output path, retry succeeded and the completion dialog
   reported the published and skipped-draft counts. A standalone GTK/WebKitGTK
   download probe saved a loopback attachment, but the Folio preview attempt
   produced no visible toast or saved file at that time. The follow-up
   installed-package check is recorded in step 8.
8. **Ubuntu package — 0.1.1 candidate and graphical package review passed
   (2026-12-23).** The authoritative
   version in `pyproject.toml` is now `0.1.1`, and Debian orders it after
   `0.1.0`. On Ubuntu 26.04.1 amd64 with
   system Python 3.14.4, GTK 4.22.4, libadwaita 1.9.1, and WebKitGTK 2.52.6,
   the final clean candidate package reports `Architecture: all`. The package
   launcher and CLI smoke test passed from outside the checkout under
   `/usr/bin/python3` using a Unicode project path with spaces. The extracted
   payload uses a private `folio_app` package and resolves templates from its
   packaged root. Two builds were byte-identical. The checksum, desktop entry,
   icon XML, 0BSD copyright, dependencies, archive contents, and absence of
   maintainer scripts were checked. The extracted payload opened the GTK/
   WebKitGTK Posts workspace on a Unicode project and closed its loopback
   server on exit. Runtime dependencies include the tested libheif HEVC and
   AV1 decoder plugins. A real generated AVIF fixture converted to WebP through
   the package fallback; DNG is omitted when system Python lacks `rawpy`.
   In Multipass `folio-step3-clean` (Ubuntu 26.04.1 amd64 Server), apt upgraded
   the existing 0.1.0 install to 0.1.1. A disposable project with a changed
   site title, published post, PNG, valid MP3, Markdown document, and revision
   kept identical source checksums across upgrade, removal, and purge. Media
   audit and published build passed after upgrade; the fresh 0.1.1 install
   after removal also built the preserved project. The VM's earlier
   `folio-smoke` project and author state remained intact. A separate
   `folio-release-desktop` Ubuntu 26.04.1 amd64 VM ran the installed package
   from the XFCE Applications menu over xrdp. GTK 4.22.4, libadwaita 1.9.1,
   and WebKitGTK 2.52.6 loaded the WebKit editor. The review covered project
   selection, posts, save protection, Markdown preview, gallery accumulation,
   separate MP3 items, document import, draft preview and published-build
   isolation, revision history, settings, resize, and maximize/restore. A
   20-step Tab sequence showed visible focus through post fields, content-item
   actions, and post actions. The saved draft reopened with its media intact;
   the local build included one published post and excluded that draft. A
   focused GTK fix in commit `059539c` marks WebKitWebView focusable. The
   updated 0.1.1 package was reinstalled in the VM; AT-SPI reported the WebKit
   document, named links and controls, and the currently focused editor link.
   Orca announced GTK shell actions. Full spoken navigation within the editor
   remains unverified.

   Native GNOME Wayland startup was checked on the primary host by extracting
   the candidate package and launching it with `GDK_BACKEND=wayland`. The
   Posts route returned HTTP 200 and AT-SPI exposed the workspace tree. A
   screenshot of that host window was unavailable, so native layout and full
   Wayland interaction remain unreviewed. For office paste, LibreOffice
   Writer-generated HTML/plain-text clipboard content was pasted and saved in
   the installed VM editor through a temporary GTK clipboard provider because
   xrdp did not forward those MIME types. The resulting Markdown preserved
   bold text and converted the table. Direct LibreOffice-to-Folio clipboard
   forwarding remains unverified. The primary host's installed 0.1.0 remains
   untouched. The repeatable procedure is in `packaging/ubuntu/README.md`.
9. **Promotion procedure prepared; promotion not performed.** The candidate
   remains on `dev/ubuntu-deb`. A history-preserving fast-forward, rollback,
   tagging, checksums, and release asset procedure is in
   `packaging/ubuntu/RELEASE-PROMOTION.md`. No merge into `main`, tag,
   published release, website deployment, or Cloudflare change was made.

### Remaining release gates

1. **Manual desktop review — partially complete; promotion remains on hold.**
   The installed package has been reviewed in the graphical Ubuntu VM using
   XFCE over xrdp. Posts, media, settings, revisions, draft isolation,
   keyboard focus, resizing, and build failure/retry dialogs were exercised.
   Native GNOME Wayland startup and its AT-SPI tree were checked on the host,
   but no screenshot was available for visual review. Orca announced GTK shell
   actions and AT-SPI exposed the named WebKit controls, but a complete spoken
   editing workflow was not confirmed. The remaining Orca check should cover
   opening a post, editing, saving, and hearing the save result.
   LibreOffice-originated rich formatting was pasted successfully through a
   GTK clipboard provider; direct clipboard forwarding from LibreOffice into
   Folio remains unverified. Review these
   remaining interaction details before promotion. The media download and
   completion toast have now been checked in the installed candidate. The
   project owner reports using a real HEIC with Folio; that use was not a
   package qualification check. No DNG sample was available.

   On 2026-12-24, a source-only lifecycle fix removed the download listener
   when its WebView retires, preventing callbacks from accumulating on WebKit's
   shared network session after project switches. A focused regression and the
   full suite passed (151 tests, 16 optional skips). The source GTK/WebKit Posts
   view opened with a disposable project and isolated XDG state. The installed
   candidate was then rebuilt and tested: its draft preview downloaded valid
   MP3 media and showed both the start and completion toast. The package SHA256
   was `f341eeb6cc3a5d254ba0a98e8e1dd1eb270df3f276e87ed61c5ecedf478e32c2`.
   On 2026-12-24, the same package was rebuilt byte for byte from this working
   tree. Its extracted launcher created and built a Unicode-path project with
   system Python; checksum and package metadata passed. The full source suite
   passed 151 tests with 16 optional skips when loopback sockets were allowed.
   This local candidate can be used for writing while the remaining graphical
   accessibility and hosted-service gates stay open.
   A subsequent 2026-12-24 local candidate fixes the desktop folder chooser:
   choosing an empty folder now fills the path field, and Open project points
   to Create site here instead of showing a missing-config dialog. The source
   suite passes 151 tests with 16 optional skips, the extracted package setup
   and build smoke test passes, and a GTK callback check confirms the empty
   folder stays selected without creating files. Its SHA256 is
   `f7a1ebbcf70c33c7b785b253e82d9c1df333307cf7dd5c1a714fd522203e03db`.
   This exact updated package still needs a normal installed GUI review.
   The next local 0.1.1 candidate also moves RSS after contact links in the
   generated header and gives it the contact links' text treatment. The
   published and draft build tests pass, as does the package smoke check. Its
   SHA256 is `23a4acc07e4fb5b18feaccd55e5582bc6ca9207467a95e445ef4710d01af3c76`.
2. **Optional image-format samples.** The project owner reports successful
   real-world use of a HEIC file with Folio. AVIF system-converter fallback was
   also checked. DNG remains unavailable in the Ubuntu package without
   optional `rawpy`; no DNG sample was available.

**Automated verification (2026-12-23):** after the GTK preview and focus fixes,
the complete suite passed 150 tests with Chromium enabled and no skips. The
independent release checks passed all 13 core and Chromium checks. The desktop
stream browser class passed all 11 tests, including preview source visibility,
per-file MP3 selection, and narrow project-path layout. Final package build
and lifecycle results are recorded in `packaging/ubuntu/README.md`.

Cloudflare Pages and D1 remain separate service gates and are not needed for
local authoring or building. New editor, menu, context-menu, theme, and broad
front-end work stays deferred until after this release.

**Workspace updates:** the desktop now opens the Posts workspace instead of
starting a blank post. The sidebar has **New post**, and an edited post has a
**Close post** link back to Posts. New posts start without a content item.
Published post headers keep the date and UTC time aligned to the right of the
title, including on narrow windows.
Settings now has a monospace font option for the generated blog and previews.
New Text items use Markdown with a server-rendered Write/Preview switch and
formatting toolbar; existing HTML-backed Text items remain editable as rich
content. Pasted office formatting converts common blocks and tables to Markdown.
Settings can enable `z.xml`, a static RSS feed of published post links with
optional summaries; it has no media enclosures and omits drafts.
Settings can also replace the published output with an empty index and
optional message. The GUI and CLI now keep source posts, media, and revision
history by default; deleting them requires an explicit choice or `--delete-data`.
Audio titles are optional, and an image gallery can accumulate files from
successive picker selections. The GTK shell already persists maximized state
and window dimensions; restoring a window position is not portable across
Wayland compositors.
Generated pages now connect system media controls to the active audio element
and refresh track metadata when playback starts or advances.

Add a keyboard-first navigation and command structure for project open/switch,
New and Close post, destinations, preview, build, search, media, history,
submissions, and settings. Evaluate a GTK menubar or command menu with visible
shortcut hints and standard Ubuntu access keys and accelerators (Alt for menu
access and Ctrl shortcuts where appropriate). Add right-click context menus for
relevant posts, media, and editing controls, with equivalent keyboard access.
Keep the primary button-based interface streamlined: menus should expose
secondary and contextual actions without hiding the common actions users need
to find quickly. Keep post editing in the shared browser editor; commands should
invoke or navigate to those shared actions rather than add a second editor UI.

### Longer-term authoring direction

Explore a more fully integrated, office-style text editor in the shared browser
authoring interface, with a cohesive editing experience comparable in
completeness to common in-browser document editors. Keep the default writing
workspace focused and uncluttered, with formatting and document actions easy to
find through a restrained toolbar, menus, and context menus. Prototype this
direction before changing the stored post format; preserve existing Markdown
and HTML-backed content and define a reversible compatibility or migration
path for any format change.

After the interaction and editor direction has settled, consider a longer-term
refactor of the authoring front-end code to make its editing, navigation, and
media workflows easier to maintain. Keep that work incremental, behavior
preserving, and tied to demonstrated product needs rather than making a broad
rewrite a prerequisite for UI improvements.

**Completed in current worktree:** the desktop sidebar loads 30 post headers at
a time and fetches older pages as the sidebar scrolls or when its accessible
button is activated; search queries the paginated endpoint. Revision history
can show a unified comparison against the current post, and the user guide now
states that history is retained until post deletion or manual removal. Every
newly selected MP3 creates its own audio item with an optional label;
existing grouped audio records remain editable. Older consecutive audio
records are presented as a group because their source format did not retain
selection-batch identity. Post actions appear both above and below the editor.
The WebKit shell routes audio downloads to the user's Downloads folder and
reports their completion or failure. Wrangler subprocesses receive the Node
directory when a desktop session discovers Wrangler outside its PATH. YouTube
items can group multiple videos under an optional item title with optional
per-video titles. Existing one-video records remain readable. Posts stream
editors now load lazily and collapse saved editors outside the active nearby
window; unsaved cards stay mounted. Preview & Build can open the selected
draft or published preview in the system browser through Folio's existing
loopback server.
The generated-site gallery lightbox supports wheel, keyboard, and pinch zoom
up to native output resolution, with panning while enlarged.

Preview & Build serves the already generated draft preview when opening the
iframe instead of rebuilding the whole site on every request. Its Refresh
control explicitly rebuilds the selected draft or published preview. This
reduces repeat load time; the first preview build and explicit refresh still
depend on project size.

Saving a post now writes the changed post and any uploaded media without
rebuilding the draft preview or scanning the published output. The editor
marks generated output as stale and points to Refresh or Build. Explicit builds
still scan and parse post metadata and stage a complete output tree so post
ordering, archives, draft inclusion, validation, and stale-file cleanup stay
consistent. A best-effort XDG build cache reuses unchanged rendered pages and
media with hard links where available. Editing an older post rerenders the
archive page containing it; changing a site setting, template, or renderer
invalidates all pages. New or edited media are processed again. Unchanged page
builds skip Markdown rendering, while a full source scan and output validation
remain for each explicit refresh or build. New chronological posts can shift
archive page boundaries and may therefore rerender several archive pages.
**Synthetic benchmark (2026-12-22):** 100 posts referencing 10,000 small PDF
files built in 3.60 seconds cold, 1.92 seconds unchanged, and 2.00 seconds
after editing one older post on this machine. This measures file-count and
cache overhead; real media size and storage speed affect first-build time.
**Automated verification (2026-12-23):** `python3 -m unittest discover -s
tests -v` passed all 116 tests; `python3 -m compileall -q src tests` and
`git diff --check` also passed. Full GTK shell visual checks remain outstanding.

Continue with real Pages and D1 verification and the clean graphical Ubuntu
package checks below. Those external and release checks remain separate from
local authoring work.

### 1. Make the desktop shell reliable

**Current block.** Keep the GTK layer small and make the shared browser editor
the complete desktop authoring experience.

1. Verify GTK 4, libadwaita, and WebKitGTK 6 initialize from packaged system
   dependencies. Give a useful error if the webview runtime is missing.
2. Confirm the embedded editor works with paths containing spaces and
   non-ASCII characters and preserves its routes, dialogs, preview, and media
   behavior.
3. Start the authoring server after project selection; stop it reliably on
   application close and handle startup or port errors in the window.
4. Check keyboard use, focus, resizing, high DPI, and screen-reader labels in
   the shell. Keep editor usability fixes in the browser editor.
5. Make build and preview actions show immediate progress and actionable
   failures. Investigate reports of the desktop closing or appearing
   unresponsive during a build; verify the window and server lifecycle.
   **Evidence update (2026-12-20):** a disposable project built successfully
   through the shared core and a live loopback `POST /api/build` request
   returned HTTP 200 with generated output; the authoring server stopped
   cleanly afterward. Ubuntu also retained an Apport crash report for the
   installed `folio 0.1.0`: it records `SIGABRT` in
   `std::__glibcxx_assert_fail`, followed by WebKitGTK frames. The user
   identified **Build and open published site**, below the Wrangler text, as
   the trigger; the post's **Publish** action above it completed. Terminal
   output records the assertion
   `std::optional<WebCore::WindowFeatures>::operator*(): this->_M_is_engaged()`
   and contains no `/api/built-site-preview` request. The WebKitGTK abort
   therefore occurs while handling the synchronous popup, before the site
   build request reaches Folio. The user confirmed the in-page published
   preview worked, then **Open in new tab** crashed in WebKitGTK with the same
   `WindowFeatures` assertion. The preview toolbar is now inline in desktop
   mode, and the GTK shell routes deliberate new-window links to the system
   browser instead of constructing child WebViews. Browser-mode new tabs stay
   unchanged. In the user's later log, the top-bar Build request returned
   HTTP 200, then the GTK worker raised `TypeError: build_worker() takes 2
   positional arguments but 3 were given`. The thread passed `self` twice;
   this is fixed and covered by a focused regression test. The posts sidebar
   now has a keyboard-accessible collapse/reopen control. Automated coverage
   passes; these latest desktop changes still need visual recheck. The
   installed 0.1.0 package differs from the checkout, so visual verification
   must run the updated source or a rebuilt package.
6. Verify text and mixed-media save/reopen/build inside the shell, including
   formatting and draft exclusion.

**Done when:** a user can open a project from the desktop app, complete the
browser editor workflow in the hosted window, preview/build correctly, and
close the app without leaving its local server running.

### 2. Complete the everyday site workflow

1. Give clear recovery for missing, moved, or read-only site folders. Keep site
   configuration in `config.toml` and application preferences in XDG state.
2. Clearly show build status and whether a preview includes drafts. Keep the
   authoring server bound to loopback and stop it on exit.
3. Finish revision recovery with a readable before/after view, restore
   confirmation, and a documented history policy. **Implemented:** history
   entries can be compared with the current post; the guide documents that
   revisions remain until post deletion or manual removal.
4. Check project settings and help around output folder, site identity, theme,
   Pages target, submission link, and D1 database in the browser editor.
   **Site identity update (2026-12-20):** Settings accepts @ handles for
   social platforms, a full HTTPS URL for Website, and renders configured
   links in the generated site's header. Existing supported profile URLs remain
   compatible; Discord URLs must point to server invites.
   The editor also reloads the site title after a settings save. The D1 name
   now has its own Settings section, separate from Pages deployment. The new
   layout still needs visual review in the installed desktop application.
   **Social field update:** Settings now offers Website, Instagram, X, YouTube,
   Discord, and Substack. Social links render as accessible icons. Discord
   accepts server invite codes and invite URLs only. Site logos sit beside the
   site name in generated headers. Processed still images and preserved
   animated GIFs have a 5 MiB output limit; source imports remain capped at
   150 MiB and published non-image files at 25 MiB.
   Substack `@` is ordinary editable text. Verify the refreshed fields in the
   WebKit desktop app.
   **Verification (2026-12-20):** focused settings, submissions, and Wrangler
   tests pass; the complete suite passes (103 tests). Folio's resolver found
   `/home/xx/.nvm/versions/node/v26.15.0/bin/wrangler` and `wrangler whoami`
   confirmed the current user session. A visual WebKit review of the Settings
   and Submissions destinations remains open.
5. Media audit already reports manifest ownership mismatches, missing files,
   unreferenced files, and unregistered references. Keep these diagnostics
   read-only unless a repair workflow is designed with confirmation and
   recovery.
6. Keep post browsing integrated with the composer using incremental loading
   in the desktop sidebar for large projects. Show the active/new post first
   and fetch older headers as the user scrolls rather than rendering the full
   project index on every route. **Implemented:** 30-item pages, scroll-triggered
   and button loading, and paginated search are in place.
7. Apply incremental loading to submissions across result pages, with clear
   loading, empty, unavailable, and error states. The desktop currently streams
   the active D1 page; loading older pages remains open.
8. Create one audio item per selected MP3 file, with an optional label for
   each. **Implemented** in the browser editor. Existing saved grouped tracks
   remain editable. Site pages pause other audio players when a new one starts,
   including players that load later. When a track ends, playback advances to
   the next audio track on the page.
9. Verify sanitized rich text paste with office and note-taking apps. The
   editor currently accepts HTML paste and falls back to plain text; retain
   supported structure and formatting and fix gaps found in compatibility
   checks.
10. **Implemented in the current worktree:** the Posts workspace is a
    chronological editing stream with eight-post batches, on-demand older
    entries, independent editor instances, and sidebar search/navigation.
    Preview & Build is a separate destination. Each post shows title, UTC
    date/time, publication state, and save state; new posts start with an
    empty composer.
11. **Implemented in the current worktree:** per-post **Hide options / Show
    options** keeps status and Save visible while collapsing secondary fields.
    Site build and confirmed Cloudflare deployment live under Preview & Build;
    draft preview and published output are labeled separately. The deployment
    confirmation stays open while Wrangler runs and shows progress plus a
    scrolling output log. Continue the visual review for any remaining unclear
    labels or actions.
12. Show save progress for uploads and server-side image normalization/builds.
    Report upload percentage when measurable, then show a concise current
    processing phase for HEIC/large-image conversion and preview rebuilding.

**Done when:** an ordinary user can move between projects, understand build
and draft state, recover a mistaken edit, and diagnose a missing asset without
using the CLI.

### 3. Finish optional hosted workflows

1. Verify Pages configuration and deployment with a real account, including
   success, failure, expired Wrangler login, and no accidental deployment.
2. Verify visitor submissions and D1 inbox reading against an isolated test
   project and database. Keep credentials out of project content and logs.
   **UI diagnosis update (2026-12-20):** the desktop Submissions page now
   streams phase messages and sanitized Wrangler stderr while the D1 read is
   running. A user-reported failure says Wrangler cannot find the configured
   `folio-submissions` database by name or binding; this identifies a database
   configuration/existence problem, but does not establish whether the account,
   schema, or login is otherwise correct. No remote database was created or
   changed, and real D1 verification remains open.
   **Preview verification (2026-12-24):** separate `f21-submissions` and
   `f21-guestbook` D1 databases were created without a payment method. A Pages
   preview accepted real Submit and public/private Guestbook POSTs. Public GET
   excluded private and locally hidden entries, and the Folio owner inbox read
   and updated remote records. Test records were deleted. Production was later
   deployed. The current Guestbook accepts only public signatures and optional
   messages; Submit stays private. Broader abuse testing remains open.
3. Add explicit inbox export and deliberate deletion. Document retention and
   require confirmation before deletion.
   JSON export and mark-handled controls are implemented. Automatic retention
   prunes handled private records after 30 days on later POSTs, and the newest
   500 public Guestbook entries are kept. Manual deletion in the owner UI is
   still open.

**Done when:** hosted claims have been exercised against real Pages and D1
resources. They do not block local site building.

### 4. Harden and qualify the Ubuntu package

1. Resolve installed templates and static assets without the source checkout
   or a writable `/usr/share/folio`; use a private Python package identity.
2. License and Debian copyright metadata are recorded as 0BSD for Folio's
   program files. Define versioning and compatibility expectations; document
   third-party notices if components are bundled into the package or site
   output.
3. Audit runtime dependencies and supported media formats using Ubuntu system
   Python, GTK, libadwaita, and WebKitGTK. Keep CLI and browser editor usable.
4. Build from a clean tree; inspect package contents, maintainer scripts, and
   a SHA-256 checksum for user data, credentials, caches, and network effects.
5. Install on a fresh graphical Ubuntu 26.04 amd64 system and complete project
   creation/open, editing, build, and preview. Check a real upgrade and remove
   or purge without altering site projects or history.

**Done when:** the installed package completes the local workflow without a
checkout or virtual environment and preserves user data across removal.

### 5. Publish the first usable release

- Exercise the shell, browser editor, mixed posts, imports, build, preview,
  revisions, settings, and errors on a graphical Ubuntu system.
- Check keyboard use, focus order, labels, resizing, high DPI, and screen-reader
  behavior. Record known limits and backup guidance.
- Publish install and upgrade instructions, supported Ubuntu version and
  architecture, checksum, supported formats, and known limitations.
- Claim Pages publishing and submissions only after their separate real
  service verification gate.

## After the first release

Use real author feedback to prioritize improvements: templates and site
appearance, media inspection, project portability and backups, and submissions
management. Keep an open-ended theme and visual customization goal for the
generated blog, including exploring how user-editable templates and styles can
change the index appearance without making upgrades overwrite user work.
Explore a conventional document toolbar and selection-aware
right-click menu after paste handling is reliable. Remove or replace the
current formatting strip and cursor link control as part of that editor work;
their selection state and insertion behavior need to be dependable before
they return. Maintain the browser editor and CLI; keep the GTK layer focused
on the application shell.
