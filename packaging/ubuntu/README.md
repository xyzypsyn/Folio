# Folio Ubuntu package preparation

The 0.1.2 maintenance candidate is documented in [MAINTENANCE.md](../../MAINTENANCE.md).
The graphical qualification record below describes earlier candidates;
0.1.2 has a separate local regression and package smoke-test record.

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

1. **Installed graphical package checked.** The 0.1.1 package was installed
   and launched from the XFCE Applications menu in the Multipass Ubuntu
   26.04.1 amd64 desktop VM. It opened the GTK 4/libadwaita/WebKitGTK editor
   on a project folder with spaces. This Ubuntu image's default GNOME Wayland
   session opened a black xrdp window and closed; the VM was configured to use
   XFCE over xrdp for the installed-package review. Separately, the candidate
   package payload was extracted on the primary host and launched in its
   native GNOME Wayland session with `GDK_BACKEND=wayland`. The Posts route
   loaded and its AT-SPI tree was available. A native-session screenshot was
   unavailable, so visual layout and full Wayland interaction remain
   unverified. The primary computer's installed 0.1.0 package was not touched.
2. **Authoring and build workflows checked in the installed app.** The review
   exercised project selection, creating and reopening a post, save protection,
   Markdown Write/Preview, multiple edited posts, revision history, settings,
   a visible keyboard focus state, resize and maximize/restore, successive
   gallery additions, selection of multiple MP3 files into separate audio
   items, and Markdown document import. The saved draft reopened with its two
   images, two MP3s, and document. Draft preview showed the draft, and the
   successful published build reported one published post and one draft while
   the published output contained only the published post. After a focused GTK
   change in commit `059539c`, the updated 0.1.1 package was reinstalled in
   this VM. Tab focus reached post fields, content actions, and post actions;
   AT-SPI exposed the focused WebKit document and named editor controls.
   LibreOffice Writer-generated HTML/plain-text content was pasted and saved
   in the editor through a temporary GTK clipboard provider. The Markdown
   output retained bold formatting and converted a table; xrdp did not forward
   Writer's rich clipboard MIME types directly.
3. **Apt lifecycle checked.** In the separate Ubuntu 26.04.1 amd64 server VM,
   apt upgraded Folio 0.1.0 to 0.1.1. Project source checksums and author state
   survived upgrade, removal, and purge. Media audit and published build
   passed after upgrade; a fresh 0.1.1 install after removal also built the
   preserved project. The project contained a site setting, published post,
   PNG, valid MP3, Markdown document, and revision history.
4. **Package payload and smoke checks passed.** Resources resolve under
   `/usr/share/folio`, and packaged modules use the private `folio_app` name.
   The package has no maintainer scripts. Two clean builds were byte-identical;
   the checksum, archive contents, desktop entry, icon XML, 0BSD copyright,
   dependencies, launcher, CLI setup, and build passed checks. `lintian` was
   unavailable. The primary system's installed 0.1.0 was not touched.
5. **Media dependency limits.** The package declares the GTK/WebKitGTK and
   libheif dependencies. The system converter handled a generated AVIF file.
   A real HEIC fixture was not available during the package check; on
   2026-12-24, the project owner reported blogging with a HEIC file in Folio.
   This use was not a separate installed-package qualification. DNG is
   unavailable without optional `rawpy`.
6. **Manual review partially open.** A screenshot showed the native GTK build
   error dialog after an intentionally unwritable output path; repairing the
   path and retrying showed a successful build dialog with correct published
   and skipped-draft counts. On 2026-12-24, the installed 0.1.1 package was
   rebuilt from the current working tree and tested in the desktop VM. Clicking
   Download audio inside the draft preview saved a valid MP3 in Downloads and
   showed both the downloading and downloaded toasts. The tested package SHA256
   was `f341eeb6cc3a5d254ba0a98e8e1dd1eb270df3f276e87ed61c5ecedf478e32c2`.
   A later local 0.1.1 candidate corrects empty-folder selection in the
   desktop project picker. Its SHA256 is
   `f7a1ebbcf70c33c7b785b253e82d9c1df333307cf7dd5c1a714fd522203e03db`.
   Source tests and package smoke checks pass, and the GTK picker callback was
   checked with an empty folder. This exact package has not had the full
   installed graphical review. Reinstall it explicitly over an installed
   0.1.1 using `sudo apt install --reinstall ./folio_0.1.1_all.deb`.
   A later local candidate adjusted generated RSS placement and styling. Its SHA256 was
   `23a4acc07e4fb5b18feaccd55e5582bc6ca9207467a95e445ef4710d01af3c76`;
   its exact installed graphical layout was not reviewed. The current candidate
   additionally bundles separate text-only Submit and Guestbook D1 workflows.
   On 2026-12-24, a Pages preview accepted real public and private Guestbook
   posts and a private Submit post. Folio read and hid an entry in remote D1;
   the public feed excluded hidden and private entries. Test records were
   removed. The forms were later deployed to the `f21p` production Pages site.
   The current Guestbook accepts only public signatures; Submit stays private.
   Its exact
   installed graphical layout still needs review. That 0.1.1 package SHA256
   is `d91c64867ddd5742ed9f00173ad260e9066e6b76669271d5dc79591ebf1df500`.
   Orca announced the GTK shell actions, and AT-SPI exposed named WebKit
   controls and the focused editor link. Full spoken navigation through the
   editor remains unverified. Direct LibreOffice-to-Folio clipboard forwarding
   and native GNOME Wayland visual review also remain unverified; only the
   extracted candidate's launch and AT-SPI tree were checked in that session.
   Review those items before promotion if they are part of the release
   acceptance criteria.
7. **Candidate status.** The local package version is `0.1.2`, which Debian
   orders after `0.1.0`. The candidate is not published; no public download is
   available. The repeatable install/upgrade/removal procedure follows below.

## Debian package

Build from a clean checkout with `sh packaging/ubuntu/build-deb.sh`. The
version comes from `pyproject.toml`. For candidate 0.1.2 the result is
`dist/folio_0.1.2_all.deb`, with a matching `.sha256` checksum file; pass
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
builds it, and checks the bundled Functions, routing, and migrations. The Python argument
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
sudo apt install ./folio_0.1.2_all.deb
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
