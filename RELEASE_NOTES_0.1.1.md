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
- An Ubuntu `.deb` candidate with bundled templates, icon, launcher, and
  documented system dependencies.

## Requirements and limitations

- The intended package target is Ubuntu 26.04 LTS, amd64.
- DNG import requires `rawpy`, which is not included in the Ubuntu package.
- Local authoring and builds do not require Cloudflare. Cloudflare Pages and
  D1 workflows have separate service qualification and are not part of this
  local desktop release claim.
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

## Installation when published

Download the package and matching checksum from the official release page,
verify the checksum, then install the local package:

```bash
sha256sum --check folio_0.1.1_all.deb.sha256
sudo apt install ./folio_0.1.1_all.deb
```

Projects are stored separately from the program. Back up the entire project,
including `content/`, `config.toml`, and `.author-history/`, before making
changes.
