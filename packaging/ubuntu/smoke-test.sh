#!/bin/sh
set -eu

source_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
python=${1:-python3}
case "$python" in
    /*) ;;
    */*) python="$(pwd)/$python" ;;
esac
version=$(python3 -c 'import pathlib, tomllib, sys; print(tomllib.loads((pathlib.Path(sys.argv[1]) / "pyproject.toml").read_text())["project"]["version"])' "$source_root")
package=${2:-"$source_root/dist/folio_${version}_all.deb"}
if [ ! -f "$package" ]; then
    echo "Build the package first: sh packaging/ubuntu/build-deb.sh" >&2
    exit 1
fi

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
dpkg-deb --extract "$package" "$stage/package"
launcher="$stage/package/usr/bin/folio"
app="$stage/package/usr/share/folio"
test -f "$app/templates/index.html.jinja"
test -f "$app/templates/_site_header.html.jinja"
test -f "$app/folio_app/__init__.py"
test ! -e "$app/src"
test -f "$app/functions/api/submit.js"
test -f "$app/functions/api/guestbook.js"
test -f "$app/migrations/0002_guestbook.sql"
test -f "$app/migrations/0003_submissions_retention.sql"
test -f "$app/static/_routes.json"
test -f "$app/authoring_static/guestbook_inbox.js"
test -f "$stage/package/usr/share/applications/folio.desktop"
test -f "$stage/package/usr/share/doc/folio/copyright"
grep -q '^Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/$' "$stage/package/usr/share/doc/folio/copyright"
grep -q '^License: 0BSD$' "$stage/package/usr/share/doc/folio/copyright"
test -x "$launcher"
test "$(dpkg-deb --field "$package" Package)" = folio
test "$(dpkg-deb --field "$package" Version)" = "$version"
test "$(dpkg-deb --field "$package" Architecture)" = all
depends=$(dpkg-deb --field "$package" Depends)
printf '%s\n' "$depends" | grep -q 'gir1.2-webkit-6.0'
printf '%s\n' "$depends" | grep -q 'libheif-plugin-aomdec'
printf '%s\n' "$depends" | grep -q 'libheif-plugin-libde265'

# A release archive contains application payload only, never a developer's
# checkout, site content, credentials, build outputs, or Python caches.
contents=$(dpkg-deb --contents "$package")
if printf '%s\n' "$contents" | grep -E '(/content/|/build/|/dist/|/\.git|/\.venv|/__pycache__/|\.pyc$|\.pem$|\.key$|\.sqlite3?$)' >/dev/null; then
    echo "Package archive contains development, site, cache, or credential files." >&2
    exit 1
fi
grep -q '^Exec=folio desktop$' "$stage/package/usr/share/applications/folio.desktop"

export XDG_CONFIG_HOME="$stage/config"
cd "$stage"
"$python" "$launcher" --help >/dev/null
site="$stage/Journal with spaces — 東京"
"$python" "$launcher" --project-dir "$site" setup >/dev/null
"$python" "$launcher" --project-dir "$site" build >/dev/null
test -f "$site/build/index.html"
test -f "$site/functions/api/submit.js"
test -f "$site/functions/api/guestbook.js"
test -f "$site/build/_routes.json"
"$python" -c 'import pathlib, sys; sys.path.insert(0, sys.argv[1]); import folio_app; from folio_app.desktop_model import create_project; from folio_app.workspaces import APPLICATION_ROOT; site = create_project(pathlib.Path(sys.argv[2])); assert (site / "config.toml").is_file(); assert APPLICATION_ROOT == pathlib.Path(sys.argv[1]).resolve(); assert pathlib.Path(folio_app.__file__).resolve().is_relative_to(APPLICATION_ROOT)' "$app" "$stage/native-site"
echo "Package launcher, CLI site setup, build, and bundled resources passed."
