# Folio Quickstart

Folio is a local browser app for writing posts and building a static site. It
does not sign in to GitHub or push files. It can deploy to Cloudflare Pages
through Wrangler after a separate confirmation. Python 3.12 or newer is
required.

## Install and start

From the program checkout, create its virtual environment and install Folio:

```bash
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
```

Choose or create a site project in a directory separate from the program
checkout:

```bash
.venv/bin/folio setup
```

Then start Folio:

```bash
.venv/bin/folio
```

Choose **Open browser editor** from the menu. The browser app opens at
<http://127.0.0.1:8765/>. Keep the terminal open while using it; press
**Ctrl+C** there to stop the app. You can also start the browser editor
directly with `.venv/bin/folio --gui`.

On Ubuntu, `.venv/bin/folio desktop` opens the same editor in Folio's own
desktop window. The older native GTK editor is available for evaluation with
`.venv/bin/folio desktop --experimental-gtk`.

## Set up your site

Use **Settings** in Folio to set the site title shown in the generated page
header and browser tab, and optional email and phone links shown in the top
bar. Settings also lets you choose the build output folder, dark mode, RSS
output, and optional Cloudflare Pages deployment details. Changes are saved to
the selected site's `config.toml`; site appearance changes apply on the next
build.

In the editor, create an entry and add text or media. Keep its status as
**Draft** while composing; drafts appear in the local preview but are excluded
from the published build. Set the status to **Published** when it should appear
in the next published build. Saving writes the project without rebuilding
generated output. Choose **Refresh** to rebuild the local
draft-inclusive preview with saved changes, or use **Build published site** to
update the deployable output without deploying it. To deploy, configure
Wrangler and the Pages project in Settings, then choose **Publish, build &
deploy** on Preview, Build & Deploy and confirm. This builds posts already
marked Published; it does not change post statuses. See the [User Guide](USER_GUIDE.md)
for detailed setup and usage.
