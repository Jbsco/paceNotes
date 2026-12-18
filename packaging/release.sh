#!/usr/bin/env bash
# Builds a release tarball of this checkout and its checksum file.
#   packaging/release.sh [OUT_DIR]     default OUT_DIR is dist
# Writes OUT_DIR/pace-notes-VERSION.tar.gz, with VERSION from git describe. It has service, page and command
# under lib/pace-notes, the bridge program built here with zig, the user unit, documents and the licence.
# packaging/files.sh lists what goes in.
set -euo pipefail
cd "$(dirname "$0")/.."
source packaging/files.sh
out=${1:-dist}
version=$(git describe --tags --match 'v*' --abbrev=8 --always --dirty)
work=$(mktemp -d -p "${TMPDIR:-/var/tmp}")
trap 'rm -rf "$work"' EXIT
root=$work/pace-notes-$version
lib=$root/lib/pace-notes
mkdir -p "$lib/bridge/build" "$root/share/systemd" "$root/share/doc" "$root/share/licenses"
install -m 644 "${programs[@]}" "${page[@]}" "${beside[@]}" "$lib/"
install -m 755 pace-notes "$lib/"
printf '%s\n' "$version" > "$lib/VERSION"
bash bridge/build.sh "$work/bridge" > /dev/null
install -m 644 "$work/bridge/pace-notes-bridge.exe" "$lib/bridge/build/"
install -m 644 packaging/pace-notes.service "$root/share/systemd/"
install -m 644 "${documents[@]}" "$root/share/doc/"
install -m 644 LICENSE "$root/share/licenses/"
mkdir -p "$out"
tarball=$out/pace-notes-$version.tar.gz
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$(git log -1 --format=%ct)" \
  -czf "$tarball" -C "$work" "pace-notes-$version"
(cd "$out" && sha256sum "$(basename "$tarball")" > "$(basename "$tarball").sha256")
echo "$tarball"
