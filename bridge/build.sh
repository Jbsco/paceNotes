#!/usr/bin/env bash
# Builds this folder's Windows programs with zig cc.
#   bridge/build.sh [OUT_DIR]     default OUT_DIR is bridge/build
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/build}
command -v zig >/dev/null 2>&1 || { echo "build: zig not found; the bridge is not built" >&2; exit 3; }
mkdir -p "$out"
flags=(-target x86_64-windows-gnu -O2 -s -Wall -Wextra)
zig cc "${flags[@]}" "$here/shm_bridge.c" -o "$out/pace-notes-bridge.exe" -lws2_32 -lwinmm
zig cc "${flags[@]}" "$here/shm_writer.c" -o "$out/shm-writer.exe"
rm -f "$out"/*.pdb
echo "built $out/pace-notes-bridge.exe"
