# Folio User Guide

This guide explains how to install Folio, keep a personal site outside the
program's GitHub repository, write and edit posts, build the site, and update
the program. For the shortest setup, see [QUICKSTART.md](QUICKSTART.md).

## What runs where

Folio is a Python command-line program with a browser interface served only
on your own computer. It does not need a GitHub login or commit/push your
source. It writes posts, media, revision snapshots, and build output only in
the selected site project. If configured, Folio can call Wrangler to deploy
the built output to Cloudflare Pages after an explicit confirmation.

The desktop application hosts the shared browser editor in WebKitGTK. The CLI
and editor use the same authoring and build code. An installed package reads
its interface and templates from `/usr/share/folio`; a source installation
reads them from its checkout. Each build refreshes the site's managed index
template and `z.css`/`z.js`. Other project assets remain in the site project,
and site-specific CSS belongs in `static/site-overrides.css`.

For a blog that should not be pushed to the program repository, keep two
directories:

| Directory | Purpose | GitHub connection |
| --- | --- | --- |
| `~/apps/f21-author` | Program source, virtual environment, and updates | Git clone; use `git pull` to update |
| `~/blogs/f21p` | Blog config, posts, media, templates, and `build/` | No `.git` directory or GitHub remote |

Because the blog project has no `.git`, Git commands in the program directory
cannot include its files in a push. A GitHub login on the computer does not
cause Folio to use that login.

## Install Folio

The first release target is Ubuntu 26.04 LTS on amd64. The 0.1.1 candidate is
not published yet, so there is no download link. When the `.deb` and matching
`.sha256` file are available from the release page, verify and install them:

```bash
sha256sum --check folio_0.1.1_all.deb.sha256
sudo apt install ./folio_0.1.1_all.deb
```

Open Folio from the applications menu or run `folio desktop`. Choose a project
folder or open an existing one. The package installs the program under
system-managed directories; it does not install or modify your site projects.

To upgrade, download the newer package and run
`sudo apt install ./folio_VERSION_all.deb`. To remove the program but keep
project folders, run `sudo apt remove folio`. Purging the package also leaves
project folders you stored elsewhere intact. Installation and applications
menu launch were checked in a disposable Ubuntu 26.04.1 amd64 VM running XFCE
over xrdp. Apt upgrade from 0.1.0, removal, and purge were checked in a
separate disposable Ubuntu VM. The candidate also started in native GNOME
Wayland, but its visual layout and full Orca spoken workflow have not been
qualified. See `packaging/ubuntu/README.md` for the release checks.

### Developer and source installation

Python 3.12 or newer is required for a source installation. On Ubuntu,
`python3` may be newer; check it with `python3 --version`. Clone the repository
and create its virtual environment:

```bash
mkdir -p "$HOME/apps"
git clone https://github.com/xyzypsyn/static-site-generator.git "$HOME/apps/f21-author"
cd "$HOME/apps/f21-author"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
```

The editable install makes the `folio` command use the code in this checkout.
If you already cloned the repository, use its existing directory instead of
cloning again. If Python 3.12 is not installed but `python3 --version` reports
3.12 or newer, use `python3` in the virtual-environment command.

To make `folio` available from any terminal directory without activating that
virtual environment, install the checkout with pipx:

```bash
sudo apt install pipx
pipx ensurepath
pipx install --editable "$HOME/apps/f21-author"
```

Open a new terminal if requested by `pipx ensurepath`. This editable install
uses the checkout; update it by fetching the repository and reinstalling
changed dependencies as described under [Update and back up](#update-and-back-up).

## Create the separate blog project

Give Folio a new or empty directory and it creates the site structure there.
It copies the templates and static assets, creates an empty posts/media area,
and does not copy the program's `.git` directory or posts:

```bash
mkdir -p "$HOME/blogs/f21p"
"$HOME/apps/f21-author/.venv/bin/folio" --project-dir "$HOME/blogs/f21p"
```

Folio refuses to initialize a non-empty incompatible directory. Existing
Folio projects can be opened by passing their path with `--project-dir`.
Selected projects are remembered in the user's XDG configuration directory;
only project paths are stored there. On every build, Folio updates the
program-managed `templates/index.html.jinja`, `static/z.css`, and `static/z.js`
from the current checkout. If an old copy differs, Folio saves it under
`.author-managed-backups/` before replacing it. Put site-specific CSS in
`static/site-overrides.css`; that file is preserved. To keep a fully custom
index template and scripts, set `sync_program_assets = false` in the site's
`[build]` table.

Typing `folio` opens a terminal menu by default. Choose **Open browser
editor**, or start the GUI directly with `folio --gui` / `folio -g`:

```bash
"$HOME/apps/f21-author/.venv/bin/folio" --project-dir "$HOME/blogs/f21p" --gui
```

It opens <http://127.0.0.1:8765/> and listens only on the local computer. Keep
the terminal running while you use the app; press **Ctrl+C** in that terminal
to stop it. To use another port, add `--port 8766`.

If you launch `folio` while your current directory is the program checkout, it
prefers the last remembered site rather than treating the source checkout as
your blog. Use `folio --setup` to choose or initialize another site.

## Persistent browser settings

Open **Settings** from the Folio navigation. The page shows the current site
directory, lets you choose the generated output directory, and can enable
Cloudflare Pages deployment. Under **Blog appearance**, choose dark mode and a
system monospace font for generated pages and previews. You can also enable an
RSS feed at `z.xml`; it lists links to published posts, with titles, dates, and
optional summaries. It does not include draft posts or media downloads. Choose **Load Pages
projects from Wrangler** to populate the project selector and production
branch from your Wrangler account. Saving writes these site-specific settings
to the site's `config.toml`; Cloudflare credentials are not stored there.
There is no CLI settings editor. To enable RSS from a terminal, set
`rss_enabled = true` in the existing `[site]` section of `config.toml`; CLI
builds then generate `z.xml`. Other settings can likewise be edited in that
file, or changed in Folio Settings.

Wrangler must be installed and logged in for project listing and deployment.
The settings page only lists project names and branches. **Publish, build &
deploy** is available on Preview, Build & Deploy when Pages is configured; it
confirms before building and uploading posts already marked Published. If the list is empty or
fails, run `wrangler whoami` and `wrangler pages project list --json` in the
terminal used to launch Folio. Run `wrangler login` if `whoami` reports that
Wrangler is not authenticated. If Wrangler works in your terminal but not in
Folio, launch Folio from that terminal so it inherits the same `PATH`.
Production branch means the branch selected for production in the Pages
project settings. If Wrangler does not report a branch, Folio fills the field
with `main`; change it if your Pages project uses another production branch.

## Create and edit posts

1. Add an optional title. Folio suggests a slug from the title, or a
   date-and-time slug when the title is blank. Slugs must be unique and use
   lowercase letters, digits, and hyphens.
2. Set the date and time. Folio stores it in UTC.
3. Keep the status as **Draft** while composing.
4. Add and order text, image gallery, audio, document, or YouTube items.
5. Save the post and use the local preview to review it.

Use **Browse existing posts** to search, preview, or edit saved posts. Editing
preserves the slug and existing media IDs. Folio keeps recoverable post and
manifest snapshots in `.author-history/`; the Revision history page can restore
a saved version. Restoring a revision does not restore deleted media files.

The Ubuntu desktop opens the Posts workspace. Choose **New post** to start an
entry; it begins with no content blocks, so add Text or media as needed. While
editing an existing post, **Close post** returns to Posts and protects unsaved
changes with the editor's leave-page prompt. Audio labels are optional.
Folio does not automatically prune revision history. Revisions remain in the
project's `.author-history/` directory until the post is deleted or you remove
that history yourself; include this directory in project backups.

The **Delete post** button on the Browse page permanently removes that post,
its media assets, and its saved revisions after confirmation. It does not
rewrite published output; run **Build published site** when ready. The CLI
equivalent is `.venv/bin/folio --project-dir "$HOME/blogs/f21p" delete my-post
--yes`. Deleted media IDs remain reserved and are not reused.

New Text items use Markdown, with a **Write/Preview** switch and formatting
toolbar. The preview uses Folio's site renderer. Pasting formatted text
converts common headings, lists, links, emphasis, code blocks, and tables to
Markdown. Existing rich HTML Text items stay in the rich editor so opening and
saving them does not convert their stored content. The separate **HTML code**
item renders sanitized markup. The Ubuntu desktop shell hosts this same browser
editor. The former GTK editor remains available only as an experimental option
through `folio desktop --experimental-gtk`. Gallery image description controls
are paused; existing saved descriptions are preserved.
Audio must be MP3. TXT, Markdown (`.md` or `.markdown`), and sanitized HTML
documents render inline. Long inline documents start collapsed with **Read
more** and can be expanded in place; TXT has an **Open TXT** link, Markdown
has an **Open MD** link, and HTML has an **Open original HTML** link. PDFs open
in a new tab with an **Open PDF** link; other supported document types, including EPUB,
Word, OpenDocument, spreadsheet, and presentation files, download from the
generated site. Document uploads are limited to 25 MiB. Documents can have an
optional title and description. YouTube items use the
privacy-enhanced `youtube-nocookie.com` embed, but still contact YouTube during
playback. Unlisted videos can be watched by anyone with the link.

A YouTube item can group multiple videos under one optional item heading.
Each video can have its own optional title. Use **Add another video** to add a
video to the current item; **Add YouTube video** creates a separate item.

Selecting multiple MP3s creates one audio item per file, each with an optional
label. Selecting more files later creates additional audio items. Existing
posts that contain grouped audio tracks remain editable. In generated pages,
**Download audio** saves the corresponding MP3; the
desktop app places downloads in the user's Downloads folder. **Settings →
Authoring defaults** can show filenames as gray suggestions for document titles
and audio labels. These suggestions stay optional and are not saved as labels.
It can also use newly uploaded image filenames as fallback alt text when enabled.
This setting is off by default; descriptive filenames work better than camera
number filenames, and existing image descriptions are left unchanged. On
browsers that support Media Session, system and lock-screen play, pause, and
seek controls follow the active audio track, including when playback advances
to the next track.

Supported still images are JPEG, PNG, WebP, GIF, BMP, TIFF, HEIC/HEIF, AVIF,
and MPO. Python installations with `rawpy` also support DNG, including iPhone
ProRAW. The Ubuntu `.deb` does not currently install `rawpy`, so DNG is not
normally offered by that package. BMP, TIFF, HEIC/HEIF, AVIF, MPO, and supported DNG
imports are converted to WebP. JPEG and WebP imports are optimized as WebP; other
still images are converted when orientation, dimensions, or size need adjusting.
Web output limits still images to 2048 pixels on the longest side while
preserving their aspect ratio. Processed still images and preserved animated GIFs are
limited to 5 MiB each; image imports may be up to 150 MiB. Existing project
media files remain untouched. For MPO and multi-image HEIF/HEIC files, the
primary picture is used; animated GIF files are preserved. Folio assigns media
filenames and IDs. Other published files remain subject to the 25 MiB
deployment limit.

HEIC/HEIF and AVIF imports need `pillow-heif` or Ubuntu's `heif-convert` and
decoder plugins. The Folio `.deb` declares the HEIC and AVIF decoder plugins
it needs for its system-converter fallback. The selected original is left
untouched when conversion creates a WebP.

The Media audit page and `folio media-audit` report missing, unregistered,
unreferenced, or misowned media. The audit is non-destructive; it does not
delete local media.

## Use Folio from the terminal

Run commands from the program checkout. Pass the blog path explicitly:

```bash
cd "$HOME/apps/f21-author"
.venv/bin/folio --project-dir "$HOME/blogs/f21p" list
.venv/bin/folio --project-dir "$HOME/blogs/f21p" build
.venv/bin/folio --project-dir "$HOME/blogs/f21p" media-audit
```

For structured editing, export a post to YAML, edit it, then import the
changes:

```bash
.venv/bin/folio --project-dir "$HOME/blogs/f21p" export my-post --output my-post.yaml
.venv/bin/folio --project-dir "$HOME/blogs/f21p" edit my-post --file my-post.yaml
```

Keep the exported `_revision` field in the YAML. Folio uses it to reject
stale edits. Existing media should remain `file` references; use `path` for
new files to import. See `.venv/bin/folio --help` and
`.venv/bin/folio edit --help` for command options.

## Build and deploy

Saving a post or changing its status updates the project and local draft
preview. **Published** controls which posts the next build includes. Choose
**Build published site** to write the deployable output directory. The
published output preview shows the last build and never rebuilds by itself.
With Pages configured, **Publish, build & deploy** asks for confirmation, then
builds posts already marked Published and uploads that output. It does not
change any post's status; drafts stay drafts and are excluded.

### Clear the published site

In **Settings → Clear site content**, enter an optional message. Folio builds
an empty `index.html` and replaces the generated output, while keeping source
posts, media, and revision history by default. This does not change Cloudflare
until you deploy. Turn off **Keep posts, media, and revision history** only if
you also intend to delete that source data; settings and site branding remain.
Back up the project folder manually first if you may need a separate archive.

The CLI provides the same action and requires confirmation:

```bash
folio --project-dir /path/to/site empty-site --yes
folio --project-dir /path/to/site empty-site --yes --keep-data --message "Back soon"
folio --project-dir /path/to/site empty-site --yes --delete-data
```

The CLI preserves source content by default; `--delete-data` explicitly deletes
posts, media, and revisions after building the empty site successfully.
`--keep-data` remains available for clarity. The optional message is
HTML-escaped before it appears on the generated index. Clearing the site never
deploys automatically.

This empty index is a one-time local build. A later normal **Deploy** rebuilds
from the project files. If you kept source data, every post still marked
**Published** returns in that build and is included in the deployment. The
optional empty-index message is not saved as a deployment setting. Check the
published output preview to see the local empty build; it does not preview the
new build that a later Deploy will upload.
To retire the Cloudflare Pages project itself instead, delete it in the
dashboard under **Workers & Pages → project → Settings → General → Delete
project**. Cloudflare says this permanently deletes the project and its
deployments; remove the custom-domain CNAME first if the project uses one.
[Cloudflare's project deletion instructions](https://developers.cloudflare.com/pages/get-started/git-integration/#delete-a-project)
cover that separate operation.

### Site logo and icon

In **Settings**, upload a logo image under Site identity. Folio stores a
resized source in `site-assets/logo.png`. Each build creates a header image
(`logo.webp`) and browser and touch icons from that image. The icon is
centered on a transparent square. The uploaded file may be up to 20 MiB.
The header image appears on the far right of the generated site's header.
To replace or remove it from the terminal, use:

```bash
folio --project-dir /path/to/site logo --file /path/to/image.jpg
folio --project-dir /path/to/site logo --remove
```

Build or deploy afterward to update the published files.

### Social links

In **Settings → Social links**, enter handles for Instagram, X, YouTube, and
Substack. The `@` is optional for the first three; Substack displays it as a
fixed prefix. Discord accepts a server invite code or a Discord server invite
URL. Website takes a full HTTPS address. Folio validates values and stores them
in the site's `config.toml` under `[site.social]`. Existing supported profile URLs
remain supported; Discord URLs must point to server invites. Old Bluesky and
TikTok values remain in config files but are no longer shown or rendered. Build
the site to update its output. These links do not require Cloudflare or Wrangler.

### Receive visitor messages

Folio builds three text-only forms. **Submit** sends a private message with an
optional name, email address, phone number, and up to 4,000 message characters.
**Contact** sends a private message with a name, email address, and up to 4,000
message characters. **Guestbook** accepts public signatures with an optional
message of up to 2,000 characters. Guestbook names default to Anonymous.
Guestbook entries appear immediately. Each form has its own D1 database and
owner inbox. The header links are off by default; enable them under Blog
appearance in Settings. Contact and Submit pages remain accessible by their
direct URLs when their links are off.

In **Settings → Visitor submissions**, choose **Check Wrangler and load D1
databases** to confirm the CLI is installed and logged in. Each form has a
**Set up this D1** button that creates a remote database if needed and applies
or checks that form's schema. It does not configure Pages bindings. For
terminal setup, use these default names or substitute the names shown in Folio
Settings. Run migrations 0001 and 0003 on the Submit database, 0004 on the
Contact database, and 0002 on the Guestbook database:

```bash
wrangler d1 create folio-submissions
wrangler d1 create folio-contact
wrangler d1 create folio-guestbook
wrangler d1 execute folio-submissions --remote --file=/path/to/folio/migrations/0001_submissions.sql
wrangler d1 execute folio-submissions --remote --file=/path/to/folio/migrations/0003_submissions_retention.sql
wrangler d1 execute folio-contact --remote --file=/path/to/folio/migrations/0004_contact.sql
wrangler d1 execute folio-guestbook --remote --file=/path/to/folio/migrations/0002_guestbook.sql
```

Bind them to the Pages project as `SUBMISSIONS_DB`, `CONTACT_DB`, and
`GUESTBOOK_DB`. In Pages **Settings → Variables and Secrets**, create a strong
random encrypted `RATE_LIMIT_SECRET` for both Production and Preview. Redeploy
each environment after changing its settings. The Pages Functions live under
the site project's `functions/api/` folder. Its `_routes.json` keeps static
pages outside the Functions request count. These forms do not require
Turnstile or file uploads.

Each form accepts at most one message per IP address per 10-minute window.
The newest 500 public Guestbook messages are kept; older ones are deleted as
new public messages arrive. The private Submit and Contact inboxes each stop
accepting messages at 500 unhandled entries. In the local Folio editor, export
records as JSON before marking them handled. Handled private records older
than 30 days are deleted when another message arrives in that form. Deletion
does not run while the forms are idle.
Public messages are unmoderated at posting time; hide unwanted entries in
**Guestbook inbox**. Distributed spam is still possible without an additional
challenge or stronger abuse controls.

Open **Submissions**, **Contact inbox**, or **Guestbook inbox** in the local
Folio editor to read the remote databases through your Wrangler login. These
owner views are not published with the site. Guestbook inbox can hide or show
public messages.
Private Guestbook records created before the public-only change remain private
in the owner view; they are never automatically published. Exported JSON may
contain private messages and contact information, so store it somewhere private.

Build the site with:

```bash
"$HOME/apps/f21-author/.venv/bin/folio" --project-dir "$HOME/blogs/f21p" build
```

The output directory is configured by `[paths].output` in the blog's
`config.toml` (default: `build`, relative to the project root). Set it to
another relative or absolute directory if desired. Drafts are excluded. The
build validates posts and media before replacing output, so a failed build
leaves the existing output unchanged.

Saving in the browser updates the source post but does not rebuild generated
pages. Use **Refresh** to rebuild the draft-inclusive local preview with saved
changes. It does not update or deploy published output. The **Browse existing
posts** page provides an overview with search, filters, preview links, and edit
links. Build separately to update the deployable output; a full build keeps
ordering and media references consistent.

On the Folio page, **Build and open published site** rebuilds the configured
output directory and opens `index.html` in a new browser window. It uses a
Python HTTP server bound to `127.0.0.1`; drafts are excluded.
**Build and open draft preview** instead includes drafts in `.author-preview`.
That preview is also served only on `127.0.0.1` and is never deployed.
On **Preview & Build**, **Refresh preview** rebuilds the draft preview. Switching
to **Published output** displays the last built artifact, including an empty
index, and does not build again. Use **Build published site** to replace that
artifact. It is available on the Folio and Browse existing posts pages;
building never deploys automatically. The CLI equivalents are `folio preview`
for a draft-inclusive preview and `folio build` for published output.

### Enable Wrangler deployment from Folio

Install Wrangler once and authenticate with your Cloudflare account:

```bash
npm install --global wrangler
wrangler login
```

In Folio **Settings → Cloudflare Pages**, enter a **New Pages project name**
and click **Create Pages project**. Folio creates a Cloudflare Direct Upload
project with Wrangler, saves it as this site's deployment target, and shows
the assigned `pages.dev` address when Wrangler returns it. The address may
include extra characters if the requested subdomain is already in use. This
does not deploy the site. To use an existing Pages project, click **Load Pages
projects from Wrangler**, select one, and save settings.

You can also create and configure a new project from the terminal:

```bash
folio --project-dir "$HOME/blogs/f21p" pages-create my-site --branch main
```

The production branch defaults to `main`. Creation is optional; you can
configure an existing project instead. In the blog's `config.toml`, Folio
keeps or sets the desired output directory and adds:

```toml
[deploy]
provider = "cloudflare_pages"
project_name = "f21p"
branch = "main"
```

Replace `main` with the production branch configured for your Pages project.
The same project and branch are used by both the GUI and CLI. This config
stores no Cloudflare credentials; Wrangler uses the local account session
created by `wrangler login`, separate from GitHub (`gh`) authentication.
The Pages project is a Direct Upload project; Cloudflare does not permit
switching it to Git integration later. Submissions via D1 require separate
database and binding setup.

After saving a post, review the preview and click **Publish, build & deploy**.
Folio asks for confirmation, builds posts already marked Published, then runs
Wrangler to upload only the configured output directory. Drafts stay drafts
and are excluded. Deployment never happens automatically on save. You can also
run the explicit CLI command:

```bash
"$HOME/apps/f21-author/.venv/bin/folio" --project-dir "$HOME/blogs/f21p" deploy
```

Deployment errors from Wrangler are shown in the browser or terminal. The
button requires Wrangler to be installed in `PATH` and already authenticated.
See Cloudflare's [Direct Upload guide](https://developers.cloudflare.com/pages/get-started/direct-upload/)
and [Pages limits](https://developers.cloudflare.com/pages/platform/limits/).
The Free plan permits 20,000 deployed files per site and each file is limited
to 25 MiB; Folio enforces those same limits by default. Media IDs are separate
from that count: they can range from `00001` to `99999`, and remain unreused
after deletion. A high ID does not add files to the deployment.

### Alternative: dashboard upload

You can still use Cloudflare's dashboard for a Pages **Direct Upload** project.
Upload the configured output directory (or a ZIP of it); this sends the built
site, not your post sources, media originals, or program checkout. See
Cloudflare's [Direct Upload guide](https://developers.cloudflare.com/pages/get-started/direct-upload/).

For a local check of the built output, open another terminal and run:

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$HOME/blogs/f21p/build"
```

If you changed `[paths].output`, replace `build` in that command with your
configured directory. Visit <http://127.0.0.1:8000/> and stop the server with
**Ctrl+C**.

## Update and back up

For the Ubuntu package, download the newer `.deb` and run
`sudo apt install ./folio_VERSION_all.deb`. The command upgrades the application in place; the
site project remains in its own folder. The release checksum file can be
checked with `sha256sum --check` before installation.

For a source installation, fetch the newest repository version:

```bash
git -C "$HOME/apps/f21-author" pull --ff-only
```

This fetches and applies source changes. It does not push or alter the
separate site directory. If dependencies changed, refresh the environment:

```bash
cd "$HOME/apps/f21-author"
.venv/bin/python -m pip install -e .
```

For a pipx installation, refresh dependencies after a release changes them with
`pipx reinstall local-static-site-generator`.

After updating Folio, the next build refreshes the managed index and scripts
in the selected site. Other files in `templates/` and `static/` stay
site-owned. Back up the entire project folder, including `content/`,
`.author-history/`, `config.toml`, and any custom templates or assets. The
program installation or checkout is not a backup of site edits.

## Common setup issues

- **`python3.12: command not found`:** use `python3` if `python3 --version`
  reports 3.12 or newer.
- **`folio: command not found`:** run the installed command by its full path,
  such as `.venv/bin/folio`, from the program checkout.
- **Project is not compatible:** make sure the selected folder has
  `config.toml`, `content/posts/`, the media manifest and directory,
  `templates/`, `static/`, and `authoring_static/`.
- **DNG upload unavailable:** the Debian package does not include `rawpy`;
  install `rawpy` in a supported source environment if you need DNG import.
- **Browser does not open:** enter `http://127.0.0.1:8765/` manually while the
  Folio process is running.
- **Port is in use:** start Folio with another port, for example
  `.venv/bin/folio --port 8766`.
