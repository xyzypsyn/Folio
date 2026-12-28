# Folio daily-use baseline

The 0.1.2 local candidate keeps the current feature set. Future work should
address bugs and usability problems encountered in use. New features and
architectural changes require a separate decision.

## Daily use and recovery

Install the local package using the commands in README.md, then open Folio
from the applications menu. Keep site projects outside this program checkout.
Save a post, check its preview, and build the published site when ready.
Cloudflare deployment remains a separate explicit action.

Back up the entire site folder before upgrades and periodically while writing.
Include hidden folders: `.author-history/` contains revisions and
`.author-managed-backups/` contains replaced managed assets. Revisions help
recover edits; an independent backup also protects against deletion or disk
failure. Restore a backup into a separate folder and open that folder in Folio.

For a bug report, record the action, error message, Folio version, and whether
the problem affects saving, preview, build, or deployment. Keep private post
content and credentials out of reports. Reproduce with a disposable project
when possible.

## Verification before another package

Run the existing Python and hosted-function checks together:

```sh
sh scripts/check.sh
```

The script defaults to `.venv/bin/python`; override with `FOLIO_TEST_PYTHON`.
For browser qualification, install Playwright in that environment and use:

```sh
FOLIO_REQUIRE_BROWSER=1 FOLIO_TEST_CHROMIUM=/snap/bin/chromium sh scripts/check.sh
```

Use the actual Chromium path on your system. The required-browser mode fails
early if the browser cannot launch. Check the test summary for skipped tests.
Tests use temporary projects; hosted-function tests use local database mocks.
They do not deploy or contact a live D1 database.

Build and check the package:

```sh
sh packaging/ubuntu/build-deb.sh
sh packaging/ubuntu/smoke-test.sh .venv/bin/python
(cd dist && sha256sum --check folio_0.1.2_all.deb.sha256)
```

The smoke script exercises the extracted package away from the checkout.
System `python3` also works when dependencies are installed.
Before distributing a release, repeat the graphical install/upgrade checks in
the package guide. Automated browser tests do not replace WebKitGTK checks.

## Scope and remaining limits

The Ubuntu package remains local and unpublished. DNG support requires optional
rawpy; it is absent from the Debian package. Native accessibility, direct office
clipboard interoperability, and live hosted-service abuse testing retain the
limitations recorded in the package guide. No new live-service qualification is
implied by local regression results.
