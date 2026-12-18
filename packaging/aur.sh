#!/usr/bin/env bash
# Updates a clone of the AUR package to a release.
#   packaging/aur.sh CLONE VERSION SHA256 [--push]
# VERSION has no leading v, and SHA256 is that of the release tarball. Copies packaging/aur/ into CLONE, sets
# pkgver, pkgrel and sha256sums, writes .SRCINFO again, builds the package from the release to check it, and
# commits. With --push the commit goes to the clone's origin. Runs as a user that may run makepkg, not root.
# AUR_SRCDEST names a folder of sources already downloaded, for a build with no network.
set -euo pipefail
usage="usage: aur.sh CLONE VERSION SHA256 [--push]"
dir=${1:?$usage} version=${2:?$usage} sum=${3:?$usage} push=${4:-}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[[ "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "aur.sh: not a sha256: $sum"; exit 2; }

cd "$dir"
previous_version=$(sed -n 's/^pkgver=//p' PKGBUILD 2>/dev/null || true)
previous_release=$(sed -n 's/^pkgrel=//p' PKGBUILD 2>/dev/null || true)
cp "$here"/aur/PKGBUILD "$here"/aur/*.install .
name=$(sed -n 's/^pkgname=//p' PKGBUILD)
sums="sha256sums=('$sum')"

write() {
    sed -i -e "s/^pkgver=.*/pkgver=$version/" -e "s/^pkgrel=.*/pkgrel=$1/" -e "s/^sha256sums=(.*)$/$sums/" PKGBUILD
    grep -qxF "$sums" PKGBUILD
    makepkg --printsrcinfo > .SRCINFO
}

release=1
if [ "$previous_version" = "$version" ] && [ -n "$previous_release" ]; then
    write "$previous_release"
    if [ -z "$(git status --porcelain)" ]; then
        echo "aur.sh: $name $version-$previous_release is already packaged"
        exit 0
    fi
    release=$((previous_release + 1))
fi
write "$release"

work=$(mktemp -d -p "${TMPDIR:-/var/tmp}")
trap 'rm -rf "$work"' EXIT
if ! BUILDDIR="$work/build" SRCDEST="${AUR_SRCDEST:-$work/src}" PKGDEST="$work/out" \
    makepkg -f --nodeps --noconfirm > "$work/makepkg.log" 2>&1; then
    cat "$work/makepkg.log"
    exit 1
fi
[ -z "${AUR_KEEP_PACKAGE:-}" ] || cp "$work"/out/*.pkg.tar.* "$AUR_KEEP_PACKAGE/"

git add PKGBUILD .SRCINFO ./*.install
git commit -q -m "Update $name to $version-$release"
echo "aur.sh: $name $version-$release built and committed"
if [ "$push" = --push ]; then
    git push -q origin HEAD:master
    echo "aur.sh: pushed"
fi
