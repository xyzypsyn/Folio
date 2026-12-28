#!/bin/sh
# Run from any directory. Browser tests require Playwright and Chromium.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
python=${FOLIO_TEST_PYTHON:-"$root/.venv/bin/python"}
if [ ! -x "$python" ]; then
    echo "Set FOLIO_TEST_PYTHON to a Python with Folio's dependencies installed." >&2
    exit 1
fi
if [ "${FOLIO_REQUIRE_BROWSER:-0}" = 1 ]; then
    "$python" -c 'import os; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); b = p.chromium.launch(headless=True, executable_path=os.environ.get("FOLIO_TEST_CHROMIUM")); b.close(); p.stop()'
fi
"$python" -m unittest discover -s tests -v
node --test tests/submit_function.mjs tests/guestbook_function.mjs
git diff --check
