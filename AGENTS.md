# Folio: guidance for coding agents

## Start here

Read `ROADMAP.md` and the relevant code before making changes. Inspect
existing project instructions, documentation, and tests before adding
new patterns. Treat the roadmap as the source for current priorities and
release gates; update it when a change materially affects those plans.

Work on the smallest coherent change that advances the requested task.
Preserve existing behavior unless the task explicitly calls for changing
it. Explain any assumptions and report verification limits.

## Product direction

Folio is a local-first tool for creating and publishing static sites.
A user should be able to open a site folder, write and arrange a post,
preview the result, and build a deployable site from the Ubuntu desktop
without needing a terminal.

The site project is the durable source of truth. Posts, media, settings,
and history should remain understandable and usable without Folio.
Preserve project data when upgrading or removing the application.

Local writing, saving, previewing, and building must work without a
Cloudflare account or Wrangler. Hosted features are optional.

## Architecture

Maintain one shared authoring experience:

- The browser editor provides the editing interface.
- The GTK desktop application provides the window, project selection,
  and the lifecycle of the local server hosting that interface.
- The CLI and editor use the same authoring and build core.

The default desktop application hosts the editor in WebKitGTK. Improve
the hosted experience through the shared editor and its integration with
the desktop shell. Do not create a second set of native GTK screens for
posts, media, settings, history, or submissions.

The experimental native GTK editor is separate from the default desktop
experience. Change it only when the task specifically calls for it.

Keep the authoring server bound to loopback. Start and stop it reliably
with the desktop application, and surface startup and port errors in a
way the user can understand.

## Desktop experience

Design the WebKit-hosted desktop interface as a cohesive workspace.
Favor clear navigation, readable labels, predictable placement, and
enough space for writing and editing mixed-media posts.

Use a left sidebar as the principal place for project navigation and
context:

- Keep the current project identifiable and provide a clear path to
  open or switch projects.
- In the posts context, show the project's posts, the current selection,
  and draft or published status. Make creating a post easy to find.
- In other contexts, show navigation or information relevant to the
  selected task. Keep the route back to posts clear.
- Support useful empty, loading, and error states.
- Adapt the layout for smaller windows, with an accessible way to
  collapse and reopen the sidebar.

Organize other destinations around real user tasks, such as media,
preview and build, and settings. Include revisions and submissions where
their existing workflows warrant them. Do not add placeholder screens
that imply unavailable functionality.

Keep the main area focused on the selected task. Preserve support for
the existing post item types and their editing behavior.

When desktop-specific presentation is necessary, use an explicit,
reliable desktop context. Reuse shared components and behavior, and
preserve the browser editor's usability.

## Authoring and publishing

- Ordinary text items use Markdown.
- HTML code items render sanitized source markup.
- Preserve supported formatting when pasting from office editors.
- New post slugs default to a readable title followed by a UTC date and
  time, unless the user chooses otherwise.
- Make save state clear and protect users from losing unsaved work.
- Treat saving, previewing, building, and publishing as distinct
  actions. Clearly identify previews that include drafts.
- Publishing to Cloudflare Pages requires a separate, explicit,
  confirmed action.
- Keep credentials out of site projects and logs.

Do not silently alter published output, project content, or user data.
Give users clear information and a recovery path before destructive
operations.

## Data and file handling

Store site configuration in the project as intended by the existing
application. Keep application preferences in the appropriate XDG
location. Do not depend on a writable installed application directory.

Handle missing, moved, unreadable, or read-only project folders with
clear errors and practical recovery options. Support paths containing
spaces and non-ASCII characters.

Preserve compatibility with existing projects and revisions. When a
format change is necessary, provide a deliberate migration or
compatibility strategy and document its consequences.

## Accessibility and interaction

Support keyboard navigation, visible focus, meaningful accessible names,
and sensible focus order. Check resizing, high-DPI display behavior, and
screen-reader labels for changed interfaces.

Use consistent language for actions and states. Prefer visible,
understandable controls over interactions that require users to discover
a gesture or memorize an icon. Provide feedback for work in progress,
success, and failure.

## Hosted features

Cloudflare Pages publishing and the optional submissions service have
their own verification gates. Keep them separate from the local
authoring workflow.

Do not claim a hosted workflow is verified solely because a mock or
local test passes. Document when real Pages or D1 verification remains
outstanding. Require deliberate confirmation for deletion of
submissions, and make retention and export behavior clear.

## Packaging and release

The first release target described in the roadmap is an amd64 `.deb`
for Ubuntu 26.04 LTS. Keep the CLI, browser editor, and desktop shell
usable in the installed package without a source checkout or a virtual
environment.

Resolve installed templates and assets from their packaged locations.
Audit runtime dependencies and avoid requiring write access to installed
application files.

Treat graphical installation, real package upgrades, removal and purge,
and hosted-service workflows as separate checks. Do not imply that
earlier CLI or server-side package checks verify the current graphical
shell.

## Implementation and verification

Before editing, trace the affected workflow from the user interface to
the shared core. Follow existing conventions where they support the
project's direction. Avoid unrelated refactors and new dependencies
without a clear need.

Run checks appropriate to the change, including existing tests where
relevant. For desktop changes, exercise the actual WebKit-hosted
interface when a graphical environment is available. For changes to
saving or building, verify that content can be saved, reopened, and
built without losing data.

If a required environment, dependency, or external service is
unavailable, state what was verified and what remains unverified.
Do not substitute a simulated check for a real release gate without
saying so.

In the final report, describe the user-visible change, the reason for
it, the checks performed, and any material limitations.