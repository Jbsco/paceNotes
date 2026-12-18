#!/usr/bin/env bash
# Tells whether anything a release installs changed between two refs.
#   packaging/changed.sh FROM TO
# Exits 0 and lists the changed paths when it did, and exits 1 when it did not.
set -euo pipefail
from=${1:?usage: changed.sh FROM TO}
to=${2:?usage: changed.sh FROM TO}
cd "$(dirname "$0")/.."
source packaging/files.sh
changed=$(git diff --name-only "$from" "$to" -- "${programs[@]}" "${page[@]}" "${beside[@]}" "${documents[@]}" pace-notes bridge LICENSE \
  packaging/pace-notes.service packaging/files.sh packaging/release.sh packaging/aur)
[ -n "$changed" ] || exit 1
printf '%s\n' "$changed"
