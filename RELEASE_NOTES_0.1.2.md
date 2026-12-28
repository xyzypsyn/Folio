# Folio 0.1.2 local maintenance candidate

Prepared 2026-12-24 as a stable feature baseline for daily use. This includes
the existing 0.1.1 working-tree changes, including Guestbook and Submit, plus:

- Serialized settings saves so overlapping independent changes cannot discard
  each other, including dark-mode changes.
- Preserved build-output settings changed while a remote Pages project creation
  request is in progress.
- Fixed package smoke checks with a relative virtual-environment Python path.
- Added a repeatable check script and maintenance/recovery guidance.

Verification on this host: Python 3.14.4, 157 Python tests passing with no skips,
including 16 Chromium browser tests; both Node hosted-function test files pass.
The extracted Debian package passes launcher, project setup, build, resource,
and archive-content checks. No live deployment or database changes were made.
The 0.1.2 graphical installation has not been requalified; earlier graphical
checks and remaining platform limitations are in the Ubuntu package guide.

The package is `dist/folio_0.1.2_all.deb`. SHA-256:

```text
63735e652d3cfaba348b2a817c0a357c7f2cf09249d749be71cd698a7349b361
```

Verify and install from this checkout:

```sh
(cd dist && sha256sum --check folio_0.1.2_all.deb.sha256)
sudo apt install ./dist/folio_0.1.2_all.deb
```

The source snapshot in `dist/folio_0.1.2_source.tar.gz` preserves this working
tree's source, including existing uncommitted changes. It is not a clean Git
release or a public distribution. Keep its checksum alongside the archive.
See [MAINTENANCE.md](MAINTENANCE.md) for the maintenance scope and repeatable checks.
