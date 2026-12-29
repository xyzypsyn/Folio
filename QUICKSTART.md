# Folio Quickstart

Folio is a local-first app for writing posts and building a static site. It
does not need a GitHub login. Saving, previewing, and building stay on your
computer; Cloudflare Pages deployment is a separate optional action.

## Install the Ubuntu desktop app

The intended first release supports Ubuntu 26.04 LTS on amd64. The local 0.1.2
candidate is in this checkout's `dist/` directory. From the checkout, verify
and install it:

```bash
cd dist
sha256sum --check folio_0.1.2_all.deb.sha256
sudo apt install ./folio_0.1.2_all.deb
```

If Folio 0.1.2 is already installed and you are replacing it with an updated
local candidate, use `sudo apt install --reinstall ./folio_0.1.2_all.deb`.

Start Folio from the applications menu, or run `folio desktop` in a terminal.
Choose a folder for your site project or open an existing Folio project.
Project files remain in that folder, separate from the program installation.
Back up the entire project folder, including `content/`, `.author-history/`,
and `config.toml`.

To upgrade, run `sudo apt install ./folio_VERSION_all.deb` with the newer
downloaded package. Remove the application with `sudo apt remove folio`;
the project folders you chose are preserved. Purging the package also leaves
those separately stored project folders intact.

Folio supports Markdown text, image galleries, audio, documents, and YouTube
embeds. DNG import requires optional `rawpy`, which is not included in the
Ubuntu package. Local writing, preview, and build do not require Cloudflare or
Wrangler.

## Developer and source installation

To work from the source checkout, use Python 3.12 or newer and create a
virtual environment:

```bash
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
```

Choose or create a project outside the program checkout with
`.venv/bin/folio setup`, then run `.venv/bin/folio desktop` for the GTK shell
or `.venv/bin/folio --gui` for the browser editor. Keep the terminal open for
the browser editor and press **Ctrl+C** to stop it.

## Set up your site

Use **Settings** in Folio to set the site title shown in the generated page
header and browser tab, and optional email and phone links shown in the top
bar. Settings also lets you choose the build output folder, dark mode, RSS
output, and optional Cloudflare Pages deployment details. Changes are saved to
the selected site's `config.toml`; site appearance changes apply on the next
build.

For visitor messages, Folio offers private **Submit** and **Contact** forms and
a public **Guestbook**. Guestbook posts appear immediately. Each form uses a
separate Cloudflare D1 database and inbox. Use **Settings → Visitor submissions**
to check Wrangler and create plus initialize databases. Follow **Receive visitor
messages** in the [User Guide](USER_GUIDE.md) for Pages bindings and retention.
No payment method, Turnstile, or media storage is needed for this text-only setup.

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
