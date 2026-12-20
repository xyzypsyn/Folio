#!/bin/sh
set -eu

source_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
python=${1:-python3}
version=$(python3 -c 'import pathlib, tomllib, sys; print(tomllib.loads((pathlib.Path(sys.argv[1]) / "pyproject.toml").read_text())["project"]["version"])' "$source_root")
package="$source_root/dist/folio_${version}_all.deb"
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
test -f "$app/functions/api/submit.js"
test -f "$stage/package/usr/share/applications/folio.desktop"

export XDG_CONFIG_HOME="$stage/config"
"$python" "$launcher" --help >/dev/null
"$python" "$launcher" --project-dir "$stage/site" setup >/dev/null
"$python" "$launcher" --project-dir "$stage/site" build >/dev/null
test -f "$stage/site/build/index.html"
test -f "$stage/site/functions/api/submit.js"
"$python" -c 'import pathlib, sys; sys.path.insert(0, sys.argv[1]); from src.desktop_model import create_project; site = create_project(pathlib.Path(sys.argv[2])); assert (site / "config.toml").is_file()' "$app" "$stage/native-site"
echo "Package launcher, CLI and native site setup, build, and bundled resources passed."
