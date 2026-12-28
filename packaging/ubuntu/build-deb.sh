#!/bin/sh
set -eu

source_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
version=$(python3 -c 'import pathlib, tomllib, sys; print(tomllib.loads((pathlib.Path(sys.argv[1]) / "pyproject.toml").read_text())["project"]["version"])' "$source_root")
output_dir=${1:-"$source_root/dist"}
if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
    SOURCE_DATE_EPOCH=$(git -C "$source_root" log -1 --format=%ct 2>/dev/null \
        || stat -c '%Y' "$source_root/pyproject.toml")
fi
case "$SOURCE_DATE_EPOCH" in
    ''|*[!0-9]*) echo "SOURCE_DATE_EPOCH must be an integer Unix timestamp." >&2; exit 1 ;;
esac
export SOURCE_DATE_EPOCH
mkdir -p "$output_dir"
output_dir=$(CDPATH= cd -- "$output_dir" && pwd)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM

app_dir="$stage/usr/share/folio"
mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/applications" \
    "$stage/usr/share/doc/folio" \
    "$stage/usr/share/icons/hicolor/scalable/apps" \
    "$app_dir/folio_app" "$app_dir/templates" "$app_dir/static" \
    "$app_dir/authoring_static" "$app_dir/functions/api" "$app_dir/migrations"

install -m 755 "$source_root/packaging/ubuntu/folio" "$stage/usr/bin/folio"
install -m 644 "$source_root/packaging/ubuntu/folio.desktop" "$stage/usr/share/applications/folio.desktop"
install -m 644 "$source_root/packaging/ubuntu/folio.svg" "$stage/usr/share/icons/hicolor/scalable/apps/folio.svg"
install -m 644 "$source_root/packaging/ubuntu/copyright" "$stage/usr/share/doc/folio/copyright"
install -m 644 "$source_root"/src/*.py "$app_dir/folio_app/"
install -m 644 "$source_root"/templates/*.jinja "$app_dir/templates/"
install -m 644 "$source_root"/static/* "$app_dir/static/"
install -m 644 "$source_root"/authoring_static/* "$app_dir/authoring_static/"
install -m 644 "$source_root"/functions/api/*.js "$app_dir/functions/api/"
install -m 644 "$source_root"/migrations/*.sql "$app_dir/migrations/"

cat > "$stage/DEBIAN/control" <<EOF
Package: folio
Version: $version
Section: editors
Priority: optional
Architecture: all
Maintainer: Folio project <noreply@github.com>
Depends: python3 (>= 3.12), python3-flask, python3-jinja2, python3-markdown, python3-pil, python3-yaml, python3-tomlkit, python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, gir1.2-webkit-6.0, gstreamer1.0-plugins-good, libheif-examples, libheif-plugin-aomdec, libheif-plugin-libde265
Description: Desktop shell and CLI for flat-file static sites
 Folio provides a desktop window for its local browser editor and a command-
 line interface for building and publishing static sites from text files.
 Site projects live in user-owned folders, separate from the installed app.
EOF

dpkg-deb --root-owner-group --build "$stage" "$output_dir/folio_${version}_all.deb"
(
    cd "$output_dir"
    sha256sum "folio_${version}_all.deb" > "folio_${version}_all.deb.sha256"
)
