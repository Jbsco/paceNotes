#!/usr/bin/env bash
# Prints the version of the next release, from this checkout's version tags.
#   packaging/next-version.sh [LINE]
# LINE is a version line such as 0.2. With it, the next release is the one after the highest tag of that line,
# or its first, v0.2.0. Without it, the line of the highest tag goes on, and a checkout with no tag starts at v0.1.0.
set -euo pipefail
line=${1:-}
cd "$(dirname "$0")/.."
tags=$(git tag -l 'v*' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V || true)
if [ -n "$line" ]; then
    [[ "$line" =~ ^[0-9]+\.[0-9]+$ ]] || { echo "next-version.sh: not a version line such as 0.2: $line" >&2; exit 2; }
    last=$(printf '%s\n' "$tags" | grep -E "^v${line//./\\.}\.[0-9]+$" | tail -1 || true)
    [ -n "$last" ] || { echo "v$line.0"; exit 0; }
else
    last=$(printf '%s\n' "$tags" | tail -1)
    [ -n "$last" ] || { echo v0.1.0; exit 0; }
fi
echo "${last%.*}.$(( ${last##*.} + 1 ))"
