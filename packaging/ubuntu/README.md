# Folio Ubuntu package preparation

This branch prepares a Debian package for Ubuntu 26.04 LTS. The first desktop
release will use a native GTK 4 and libadwaita editor written with PyGObject.
It will use the existing Python site model and builder. It will not embed the
browser editor in a WebKit view. Package installation must not copy or alter
a user's site project.

## Intended installed layout

- `/usr/bin/folio` provides the terminal command.
- Application code and resources live under system-managed directories. The
  exact Python package layout will be chosen after a clean install test.
- `/usr/share/applications/folio.desktop` launches the native GTK editor.
- The CLI keeps the existing browser editor available as a separate option
  during the transition. The application launcher opens GTK.
- Project content, builds, history, and user settings remain in writable user
  directories. The package must never install a project under `/usr`.

## Work needed before a usable package

1. Build the native GTK 4 and libadwaita application using the system
   `python3-gi` bindings. Begin with project selection, post list, text
   editing, save, build, and preview controls. Add media authoring, settings,
   deployment, history, and submissions before claiming full editor parity.
   Keep all site operations in the shared Python core.
2. Separate program resources from the checkout path. Today
   `src/workspaces.py`, `src/webapp.py`, and `src/builder.py` derive template
   and static-file paths from `__file__`. The package must resolve installed
   resources without treating the program directory as a writable project.
3. Choose a private Python module name or package layout. The current
   top-level `src` name is too generic for installation into a shared Python
   module directory. Preserve or migrate the existing
   `~/.config/author/state.json` recent-project list.
4. Audit runtime dependencies on Ubuntu 26.04. In particular, verify
   `pillow-heif` and `rawpy` availability and Python 3.14 compatibility.
   Keep image formats with unavailable dependencies explicit in the UI.
5. Add Debian metadata, launcher, icon, and package build rules. Keep the
   existing `folio` command as the CLI entry point.
6. Build the package in an Ubuntu 26.04 environment and test installation,
   first launch, site creation, editing, preview, deployment, upgrade, and
   removal. Test that uninstalling Folio leaves site projects intact.

## Completion checks for the first package

- `folio --help` works from a fresh terminal after installation.
- Folio appears in the application launcher and starts without using the
  source checkout or a browser window.
- The native editor can complete the core writing and publishing workflow
  before it becomes the default launcher.
- Creating and editing a site uses a directory owned by the current user.
- The full test suite passes against the package's Python environment.
- `dpkg-deb --contents` contains no project content or user credentials.
- Upgrade and removal leave existing site projects untouched.

The native GTK editor and package layout will be developed together on this
branch. The browser editor can remain available from the CLI during the
transition.

## First native editor slice

Run `folio desktop` to open the GTK window. On the development checkout, the
virtual environment may not see Ubuntu's system `python3-gi` package. With
matching Python versions, launch it using:

```bash
PYTHONPATH=/usr/lib/python3/dist-packages .venv/bin/folio desktop
```

The finished Debian package will use system Python dependencies and will not
need this development-only environment setting. The window creates new sites
in new or empty folders, opens existing sites, lists posts, creates and edits
single-text-item posts, and builds
the published site. Posts with multiple or media items are visible but
read-only in this first slice. The **Open preview** action opens the generated
site in the system browser. This preview action does not make the editor a
web view. A configured Pages target enables **Deploy to Pages**, which asks
for confirmation before building and uploading with Wrangler. The desktop
launcher uses the Folio icon.

## Prototype Debian package

Build from the checkout with `sh packaging/ubuntu/build-deb.sh`. The result is
`dist/folio_0.1.0_all.deb`, with a matching `.sha256` checksum file; pass
another directory as the script argument to place both files elsewhere. The
package installs `/usr/bin/folio`, the desktop launcher,
an icon, and the Python code and bundled site resources under
`/usr/share/folio`. User projects are not included. The launcher uses system
Python and GTK packages, with dependencies declared in the package control
file. `folio desktop` opens the native editor; `folio serve` still opens the
browser editor.

The package has been built on Ubuntu 26.04.1 LTS. Its extracted contents
have been used to initialize and build a site, and `apt-get -s install`
resolves the declared dependencies. It has **not** been installed. System
Python imports, upgrade behavior, and desktop launcher behavior still need
to be tested after a real installation.
Run `sh packaging/ubuntu/smoke-test.sh /path/to/python` after building. This
extracts the package to a temporary directory, checks the Debian metadata,
launcher and desktop entry, rejects development/site/cache/credential files,
then runs the launcher from outside the checkout, creates a user-owned site,
builds it, and checks the bundled submission Function. The
Python argument must have Folio's dependencies installed; use the development
virtual environment until system dependencies are installed.
The package uses Ubuntu's `heif-convert` and HEIC decoder packages to import
HEIC/HEIF photos without the optional `pillow-heif` Python binding. These are
declared apt dependencies and should be installed with the `.deb`. DNG import
still needs `rawpy`; other supported formats work without it. Before
a release, add project copyright/license metadata and test installation,
upgrade, removal, and a clean desktop launch.

The native item manager uses GTK's inline media controls for audio preview,
including the scrub timeline. GStreamer good plugins are a package dependency
so MP3 decoding is available on a clean installation. Closing the item manager
pauses its audio players.

### Ubuntu Server package check

On 2026-12-19, `folio_0.1.0_all.deb` was installed with apt in the Multipass
Ubuntu 26.04.1 LTS amd64 instance `unknown2`. Apt resolved and installed the
declared dependencies. The installed launcher passed `folio --help`; GTK 4
and libadwaita introspection imports succeeded. As the instance is Ubuntu
Server without a display, the graphical window and desktop-menu launch were
not exercised.

The installed CLI initialized `/home/ubuntu/folio-site` as the ordinary
`ubuntu` user and built `build/index.html`. An upgrade check used a temporary
0.0.9 package made from the 0.1.0 archive, then upgraded it to 0.1.0 with apt.
A test post and the project config survived. Package removal and purge also
left the test post, config, and generated build intact. This checks the
package lifecycle and project preservation, but the synthetic 0.0.9 artifact
does not replace an upgrade test from a genuinely released older package.
