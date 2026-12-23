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

The Debian package installs the application under the private `folio_app`
Python package name rather than the generic source-checkout `src` name. Site
templates and assets resolve from `/usr/share/folio`; user projects remain
writable and separate. The package does not install `rawpy`, so DNG is omitted
when system Python lacks it (as on the checked Ubuntu 26.04 host). HEIC/HEIF and
AVIF use the declared `heif-convert`, `libheif-plugin-libde265`, and
`libheif-plugin-aomdec` fallback packages.

## Release qualification status

1. **Extracted payload checked.** The Ubuntu 26.04.1 amd64 system Python
   launched the GTK/WebKitGTK shell on a Unicode project path with spaces,
   served its published preview, and closed both local ports. The desktop
   launcher from a clean dpkg install and application menu remains unverified.
2. **Open.** Check an installed package in a disposable graphical system for
   preview links, media playback, external links, keyboard behavior, and
   shutdown.
3. **Checked in the extracted payload.** Resources resolve under
   `/usr/share/folio`, and packaged modules use the private `folio_app` name.
4. **Partly checked.** The XDG recent-project state path remains
   `~/.config/author/state.json`; preservation through a genuine package
   upgrade remains open.
5. **Partly checked.** The package declares the installed GTK/WebKitGTK and
   libheif dependencies. The system converter handled a generated AVIF file;
   DNG is hidden without `rawpy`. No real HEIC or DNG fixture was available.
6. **Version candidate.** The local release candidate is `0.1.1`, which Debian
   orders after `0.1.0`. The primary development machine still has `0.1.0`;
   do not install a candidate over that copy during qualification.
7. **Partly checked.** The smoke test rejects development and user files, the
   package has no maintainer scripts, and repeated builds with a fixed source
   epoch match. Repeat the final build from the committed clean candidate.
8. **Open.** Install, upgrade, removal and purge need a disposable Ubuntu
   system. Compare a real project and its revision history before and after.

## Debian package

Build from a clean checkout with `sh packaging/ubuntu/build-deb.sh`. The
version comes from `pyproject.toml`. For candidate 0.1.1 the result is
`dist/folio_0.1.1_all.deb`, with a matching `.sha256` checksum file; pass
another directory as the script argument to place both files elsewhere. The
package installs `/usr/bin/folio`, the desktop launcher, an icon, and the
Python code and bundled site resources under `/usr/share/folio`. User projects
are not included. The build uses `SOURCE_DATE_EPOCH` when set, otherwise the
source commit time, so repeated builds from the same source produce the same
archive. `folio desktop` opens the WebKitGTK shell; `folio serve` opens the
browser editor in the system browser.

The 0.1.0 package was previously built and its extracted contents were used to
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
environment until system dependencies are installed. An alternate package
artifact can be passed as the second argument when qualifying a build outside
the checkout's `dist` directory.
