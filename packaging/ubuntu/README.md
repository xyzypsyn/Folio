# Folio Ubuntu package preparation

The Ubuntu desktop app is a small GTK 4 and libadwaita shell around Folio's
existing browser editor. The editor is served by Folio on loopback and loaded
in WebKitGTK 6. The shell owns the window, project selection, and local server
lifecycle; post editing and site workflows stay in the browser editor.

Package installation must not copy or alter a user's site project.

## Intended installed layout

- `/usr/bin/folio` provides the terminal command and desktop launcher entry.
- Application code and resources live under system-managed directories.
- `/usr/share/applications/folio.desktop` launches `folio desktop`.
- The CLI continues to provide `folio serve` and `folio --gui` for opening the
  editor in the system browser.
- Project content, builds, history, and user settings remain in writable user
  directories.

## Desktop shell

`folio desktop [--project-dir PATH]` opens the GTK application shell. With a
project path, it starts the browser editor server on an available loopback
port and loads it in WebKitGTK. Without a path, the shell offers project open,
creation, and recent-project choices. Closing the app stops its authoring
server. The header provides project open, open-folder, and published-build
actions; window size and maximized state are saved in the user's application
configuration. The previous GTK editor remains in
`src/desktop_gtk_experimental.py`, available only through
`folio desktop --experimental-gtk`.

The package needs GTK 4, libadwaita, WebKitGTK 6 introspection, Flask, and the
shared Python dependencies. The Ubuntu WebKitGTK introspection package is
`gir1.2-webkit-6.0`; it supplies the GTK 4 WebKit API used by the shell. Keep
this dependency aligned with the supported Ubuntu release.

## Remaining package work

1. Confirm the shell imports and opens the editor in the Ubuntu 26.04 package
   environment, including project paths with spaces and non-ASCII characters.
2. Test the desktop launcher from a clean graphical install. Check preview
   links, media playback, external links, and server shutdown when the window
   closes.
3. Separate program resources from the checkout path. The package must resolve
   templates and static files from installed paths without treating the
   program directory as a writable project.
4. Choose a private Python module name or package layout and preserve the
   existing `~/.config/author/state.json` recent-project list.
5. Audit supported image formats and runtime dependencies using Ubuntu system
   Python. Keep optional format support explicit in the UI and documentation.
6. Define versioning and compatibility guidance. Keep the command,
   application name, desktop file, icon, and help text consistent. The
   program uses 0BSD; the package installs machine-readable Debian copyright
   metadata at `/usr/share/doc/folio/copyright`.
7. Build repeatably from a clean tree; inspect archive contents and maintainer
   scripts for project content, credentials, caches, development files, and
   network side effects.
8. Check install, upgrade, removal, and purge. Existing site projects and
   history must remain untouched.

## Prototype Debian package

Build from the checkout with `sh packaging/ubuntu/build-deb.sh`. The result is
`dist/folio_0.1.0_all.deb`, with a matching `.sha256` checksum file; pass
another directory as the script argument to place both files elsewhere. The
package installs `/usr/bin/folio`, the desktop launcher, an icon, and the
Python code and bundled site resources under `/usr/share/folio`. User projects
are not included. `folio desktop` opens the WebKitGTK shell; `folio serve`
opens the browser editor in the system browser.

The package was previously built and its extracted contents were used to
initialize and build a site. A server-only Ubuntu 26.04.1 package check
verified apt installation, CLI site creation/build, a synthetic-version
upgrade, and removal/purge preserving the project. That check predates the
WebKitGTK shell and does not verify a graphical launch. Repeat package and
desktop checks after the shell dependency change.

Run `sh packaging/ubuntu/smoke-test.sh /path/to/python` after building. It
extracts the package to a temporary directory, checks Debian metadata, the
launcher and desktop entry, rejects development/site/cache/credential files,
then runs the launcher from outside the checkout, creates a user-owned site,
builds it, and checks the bundled submission Function. The Python argument
must have Folio's dependencies installed; use the development virtual
environment until system dependencies are installed.
