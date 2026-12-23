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
   served its published preview, and closed both local ports. Source GTK runs
   also exercised the project picker, Posts stream, media editing, Preview &
   Build, settings, project switching, build failure recovery, and shutdown.
   The 0.1.1 extracted payload opened Posts and closed its authoring server.
   The actual package `folio desktop` launcher was run under system Python
   with isolated XDG settings and a Unicode project; Posts loaded and its
   loopback server closed on exit. On Multipass `folio-step3-clean` (Ubuntu
   26.04.1 amd64 Server), apt upgraded 0.1.0 to 0.1.1 and a separate fresh
   0.1.1 install passed. Project content, media, site settings, history, and
   the VM's prior `folio-smoke` project survived upgrade, removal, and purge;
   media audit and published build passed. This server VM has no applications
   menu, so launch from an installed graphical desktop remains unverified.
2. **Manual review remains.** The GTK test automated dialog choices and
   exercised Chromium keyboard save tests, but did not visually review native
   dialogs/toasts, revision history, screen-reader output, or real clipboard
   content from office applications. Complete these checks on the installed
   package using the disposable-system procedure below.
3. **Checked in the extracted payload.** Resources resolve under
   `/usr/share/folio`, and packaged modules use the private `folio_app` name.
4. **Checked across apt operations.** `~/.config/author/state.json` and
   project source checksums remained unchanged across upgrade, removal, and
   purge in the Multipass VM.
5. **Partly checked.** The package declares the installed GTK/WebKitGTK and
   libheif dependencies. The system converter handled a generated AVIF file;
   DNG is hidden without `rawpy`. No real HEIC or DNG fixture was available.
6. **Version candidate.** The local release candidate is `0.1.1`, which Debian
   orders after `0.1.0`. The primary development machine still has `0.1.0`;
   it has not been changed during qualification.
7. **Checked for the local candidate.** The smoke test rejects development and
   user files. The package has no maintainer scripts. Two clean builds were
   byte-identical; the checksum, archive contents, desktop entry, icon XML,
   0BSD copyright, dependencies, launcher, CLI setup, and build passed checks.
8. **Apt lifecycle checked; graphical app-menu check remains.** On the Ubuntu
   26.04.1 amd64 Server VM, apt upgraded an installed 0.1.0 package to 0.1.1,
   removed it, and directly purged a fresh 0.1.1 install. Project and user
   state survived. The VM has no desktop session; do not replace the primary
   system's installed 0.1.0 to check the application menu there.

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

## Disposable Ubuntu installation and upgrade check

Use a clean graphical Ubuntu 26.04 LTS amd64 virtual machine. Take a VM
snapshot first. Do not perform this procedure on a system whose Folio install
or user data must be preserved. Copy in the previous `folio_0.1.0_all.deb`,
the candidate `folio_0.1.1_all.deb`, and both checksum files. Verify each file:

```bash
sha256sum --check folio_0.1.0_all.deb.sha256
sha256sum --check folio_0.1.1_all.deb.sha256
```

Install the previous package and make a disposable project through the
application or CLI. Add a post, upload a small image and MP3, save an edit so
the project has revision history, and set a non-default site title. Close the
application. Record the project and state paths, then make a content snapshot:

```bash
project="$HOME/Folio qualification project"
state="$HOME/.config/author"
tar --sort=name --mtime='UTC 2000-01-01' --owner=0 --group=0 --numeric-owner \
  -cf "$HOME/folio-project-before.tar" -C "$project" .
if [ -d "$state" ]; then
  tar --sort=name --mtime='UTC 2000-01-01' --owner=0 --group=0 --numeric-owner \
    -cf "$HOME/folio-xdg-before.tar" -C "$state" .
fi
```

Also record the installed version and project file list:

```bash
dpkg-query -W -f='${Version}\n' folio
find "$project" -type f -printf '%P\n' | sort
```

Upgrade in place, open Folio from the applications menu, open the saved
project, inspect the post and revision history, save another edit, and build
the published site. Confirm the title, image, and audio still work. Then
compare project files and state with the recorded snapshot/list. Revisions
created by the intentional new edit should be the only expected additions.

```bash
sudo apt install ./folio_0.1.1_all.deb
dpkg-query -W -f='${Version}\n' folio
find "$project" -type f -printf '%P\n' | sort
```

Finally close Folio and remove it, checking the project and XDG state after
each operation:

```bash
sudo apt remove folio
test -f "$project/config.toml"
test -d "$project/.author-history"
sudo apt purge folio
test -f "$project/config.toml"
test -d "$project/.author-history"
```

Record Ubuntu release and architecture, package hashes, apt/dpkg output,
desktop launch result, project comparison, build result, and the state of
project media and revisions after remove and purge. Restore or discard the VM
snapshot when finished. This procedure checks only local installation and
authoring; Pages and D1 require their own isolated service qualification.
