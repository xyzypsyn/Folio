# AGENTS.md

## What Folio is
Local-first Python static site generator. CLI + browser editor served at
127.0.0.1. Site projects live outside the program checkout. Read
README.md and ROADMAP.md before planning changes.

## Architecture rules
- The browser editor (`src/webapp.py`, `src/authoring.py`) is the canonical
  editor. Do not fork authoring, build, or media logic into another UI;
  new interfaces call into these modules.
- Anything that renders the editor without a browser (desktop shell,
  webview) is a thin wrapper: window, server lifecycle, project selection,
  native chrome. No reimplementation of editing features.
- The GTK editor is experimental. Do not delete it, do not extend it with
  features that exist in the browser editor.

## Technical constraints
- Python 3.12+ only; no new language runtime; no bundled browser engine.
- Network access is limited to 127.0.0.1, except the explicit Cloudflare
  Pages deploy flow via Wrangler.
- Persistent state goes in the project's `config.toml` / `state.json`;
  posts and media in their existing files and `content/media/manifest.json`.
  No database.

## Definition of done
- Existing test suite passes; new paths (server lifecycle, missing project,
  failed server start) have tests.
- `folio --gui` behaviour unchanged unless the task explicitly says so.
- Package/packaging changes verified on a clean install of the target
  Ubuntu release, or explicitly reported as unverified.
- Report contradictions with this file instead of working around them.