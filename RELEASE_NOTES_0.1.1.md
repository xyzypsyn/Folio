# Folio 0.1.1 release candidate

This file records the local release candidate. The package has not been
published and no public download is available yet.

## What is included

- A GTK 4 desktop window hosting Folio's shared WebKitGTK authoring interface.
- Local project creation and selection, post editing, media management,
  revisions, preview, and published-site builds.
- Markdown text, galleries, one MP3 audio item per file, document items, and
  YouTube embeds.
- Reliability fixes for Markdown saves, multiple unsaved post editors,
  overlapping saves and media registration, and builds during concurrent edits.
- Recoverable Clear site failures, safer cached output replacement, and
  desktop server shutdown and build error handling.
- Keyboard focus for the GTK-hosted WebKit editor, with named controls exposed
  through the Ubuntu accessibility tree.
- The desktop folder chooser keeps an empty folder selected so a new site can
  be created there without a missing-config error.
- Generated site headers use one layout across pages: contact links, RSS,
  Guestbook, and Submit, with matching text-link styling.
- Optional text-only Submit and Guestbook forms backed by separate D1 databases.
  Submit is private; Guestbook is public and entries appear immediately. Its
  display name defaults to Anonymous and its message is optional. The local
  owner view can hide entries and
  export records before retention removes them. Guestbook inbox opens before its
  remote query completes, and cancelled desktop navigations keep the editor open.
- An Ubuntu `.deb` candidate with bundled templates, icon, launcher, and
  documented system dependencies.

## Requirements and limitations

- The intended package target is Ubuntu 26.04 LTS, amd64.
- DNG import requires `rawpy`, which is not included in the Ubuntu package.
- Local authoring and builds do not require Cloudflare. Text-only Submit and
  Guestbook posting, owner view access, and hiding were exercised on a
  Cloudflare Pages preview with real D1 databases. The generated site is also
  deployed at `f21p.pages.dev`.
- Guestbook messages publish without moderation. The newest 500 public
  messages remain; the private Submit inbox stops at 500 unhandled entries, and
  handled private entries are removed after 30 days when later messages arrive. Export
  records you want to keep. Turnstile is not required by this candidate.
- The package passed install and graphical app-menu launch in a disposable
  Ubuntu 26.04.1 amd64 VM using XFCE over xrdp, plus apt upgrade from 0.1.0,
  removal, and purge checks in a separate disposable Ubuntu VM. The extracted
  candidate payload also started in native GNOME Wayland and exposed its
  editor accessibility tree, but native visual layout and complete Orca
  spoken navigation remain unverified. Keyboard focus and build error/retry
  dialogs were reviewed in the VM. LibreOffice-generated rich content was
  pasted successfully through a temporary GTK clipboard provider; direct
  office-app clipboard forwarding remains unverified. See
  `packaging/ubuntu/README.md` for the complete qualification record.

## Install the local candidate

From this checkout, verify the package and install it on Ubuntu 26.04 amd64:

```bash
cd dist
sha256sum --check folio_0.1.1_all.deb.sha256
sudo apt install ./folio_0.1.1_all.deb
```

The candidate package SHA256 is
`d91c64867ddd5742ed9f00173ad260e9066e6b76669271d5dc79591ebf1df500`
and is recorded in `dist/folio_0.1.1_all.deb.sha256`.
It includes the desktop download-listener and folder-picker fixes and the
visitor forms in the current working tree. If 0.1.1 is already installed, use
`sudo apt install --reinstall ./folio_0.1.1_all.deb` from `dist/`. The package
has not been published.

Projects are stored separately from the program. Back up the entire project,
including `content/`, `config.toml`, and `.author-history/`, before making
changes.
