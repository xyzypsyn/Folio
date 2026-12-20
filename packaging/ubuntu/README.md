# Folio Ubuntu package preparation

This branch prepares a Debian package for Ubuntu 26.04 LTS. The first package
should install the current Python CLI and browser editor. A later GTK editor
can use the same site model and builder. Package installation must not copy
or alter a user's site project.

## Intended installed layout

- `/usr/bin/folio` provides the terminal command.
- Application code and bundled templates, JavaScript, and CSS live under
  system-managed directories. The exact Python package layout will be chosen
  after a clean install test.
- `/usr/share/applications/folio.desktop` provides the Folio launcher. The
  initial launcher may open the existing browser editor. A GTK launcher will
  replace that entry when the native editor is ready.
- Project content, builds, history, and user settings remain in writable user
  directories. The package must never install a project under `/usr`.

## Work needed before a usable package

1. Separate program resources from the checkout path. Today
   `src/workspaces.py`, `src/webapp.py`, and `src/builder.py` derive template
   and static-file paths from `__file__`. The package must resolve installed
   resources without treating the program directory as a writable project.
2. Choose a private Python module name or package layout. The current
   top-level `src` name is too generic for installation into a shared Python
   module directory. Preserve or migrate the existing
   `~/.config/author/state.json` recent-project list.
3. Audit runtime dependencies on Ubuntu 26.04. In particular, verify
   `pillow-heif` and `rawpy` availability and Python 3.14 compatibility.
   Keep image formats with unavailable dependencies explicit in the UI.
4. Add Debian metadata, launcher, icon, and package build rules. Keep the
   existing `folio` command as the CLI entry point.
5. Build the package in an Ubuntu 26.04 environment and test installation,
   first launch, site creation, editing, preview, deployment, upgrade, and
   removal. Test that uninstalling Folio leaves site projects intact.

## Completion checks for the first package

- `folio --help` works from a fresh terminal after installation.
- Folio appears in the application launcher and starts without using the
  source checkout.
- Creating and editing a site uses a directory owned by the current user.
- The full test suite passes against the package's Python environment.
- `dpkg-deb --contents` contains no project content or user credentials.
- Upgrade and removal leave existing site projects untouched.

The GTK interface will be developed on this branch after the current package
layout is proven. Both editors should call the shared Python core. The browser
editor can remain available from the CLI during the transition.
